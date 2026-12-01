# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""OpenAI-compatible custom provider adapter for Odoo 19 native AI."""

import json

from odoo.exceptions import AccessError, UserError

from ..models.res_config_settings import (
    DEFAULT_API_MODE,
    DEFAULT_TIMEOUT,
    PARAM_API_KEY,
    PARAM_API_MODE,
    PARAM_ENABLED,
    PARAM_MODEL,
    PARAM_TIMEOUT,
    PARAM_URL,
)

_VALID_MODES = ("chat_completions", "responses")
CUSTOM_MODEL_PREFIX = "custom:"


def _parse_timeout(raw_value) -> int:
    try:
        timeout = int(raw_value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    return max(timeout, 1)


def get_custom_provider_config(env) -> dict | None:
    """Return custom provider settings when enabled and configured, else None."""
    params = env["ir.config_parameter"].sudo()
    enabled = str(params.get_param(PARAM_ENABLED, "")).lower() in ("true", "1", "yes")
    url = (params.get_param(PARAM_URL) or "").strip().rstrip("/")
    if not enabled or not url:
        return None
    api_mode = (params.get_param(PARAM_API_MODE) or DEFAULT_API_MODE).strip()
    if api_mode not in _VALID_MODES:
        api_mode = DEFAULT_API_MODE
    return {
        "url": url,
        "model": (params.get_param(PARAM_MODEL) or "").strip(),
        "api_key": (params.get_param(PARAM_API_KEY) or "").strip(),
        "api_mode": api_mode,
        "timeout": _parse_timeout(params.get_param(PARAM_TIMEOUT)),
    }


def _resolve_custom_record(env, llm_model: str) -> dict:
    raw_id = llm_model[len(CUSTOM_MODEL_PREFIX) :]
    try:
        rec_id = int(raw_id)
    except ValueError as err:
        raise UserError(
            env._("Invalid custom AI model reference: %s", llm_model)
        ) from err
    rec = env["ai.privacy.llm.model"].sudo().browse(rec_id).exists()
    if not rec or not rec.active:
        raise UserError(
            env._("The selected custom AI model no longer exists or is archived.")
        )
    if rec.company_id and rec.company_id not in env.companies:
        raise AccessError(
            env._("The selected custom AI model belongs to another company.")
        )
    return rec.to_provider_config()


def resolve_custom_provider_config(env, llm_model: str | None = None) -> dict | None:
    """Resolve provider config for a custom:<id> model, default record, or settings."""
    if isinstance(llm_model, str) and llm_model.startswith(CUSTOM_MODEL_PREFIX):
        return _resolve_custom_record(env, llm_model)
    if "ai.privacy.llm.model" in env:
        default_rec = (
            env["ai.privacy.llm.model"]
            .sudo()
            .search(
                [
                    ("is_default", "=", True),
                    ("company_id", "in", [env.company.id, False]),
                ],
                order="company_id desc, sequence, id",
                limit=1,
            )
        )
        if default_rec:
            return default_rec.to_provider_config()
    return get_custom_provider_config(env)


def should_use_custom_embedding(cfg: dict | None) -> bool:
    """Only route /embeddings to a custom endpoint when explicitly enabled."""
    if not cfg:
        return False
    return bool(cfg.get("use_for_embeddings") or cfg.get("embedding_url"))


def _build_headers(cfg: dict) -> dict:
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    return headers


def _extract_content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    return ""


def _normalize_gemini_item(item: dict) -> dict | None:
    role = "assistant" if item.get("role") == "model" else item.get("role", "user")
    text = _extract_content_text(item.get("parts"))
    return {"role": role, "content": text} if text else None


def _normalize_input_item(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    if "parts" in item:
        return _normalize_gemini_item(item)
    if item.get("type") == "function_call_output":
        return {
            "role": "tool",
            "tool_call_id": item.get("call_id", ""),
            "content": str(item.get("output", "")),
        }
    role = item.get("role")
    if not role:
        return None
    if item.get("tool_calls") or role == "tool":
        msg = dict(item)
        if "content" in msg and msg["content"] is not None:
            msg["content"] = str(msg["content"])
        return msg
    content = item.get("content")
    text = _extract_content_text(content)
    return {"role": role, "content": text} if text else None


def _split_history_and_tool_loop(inputs) -> tuple[list[dict], list[dict]]:
    msgs = [m for m in (_normalize_input_item(i) for i in (inputs or ())) if m]
    for idx, msg in enumerate(msgs):
        if msg.get("tool_calls") or msg.get("role") == "tool":
            return msgs[:idx], msgs[idx:]
    return msgs, []


def _build_file_messages(files) -> list[dict]:
    msgs = []
    for fitem in files or ():
        if not isinstance(fitem, dict):
            continue
        mime = fitem.get("mimetype", "")
        val = fitem.get("value")
        if not val:
            continue
        if mime == "text/plain":
            msgs.append({"role": "user", "content": str(val)})
        elif mime.startswith("image/"):
            msgs.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{val}"},
                        }
                    ],
                }
            )
    return msgs


def _build_tools_payload(tools: dict) -> list[dict]:
    payload = []
    for name, spec in tools.items():
        desc, _allow_end, _fn, schema = spec
        payload.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": desc or "",
                    "parameters": schema or {"type": "object", "properties": {}},
                },
            }
        )
    return payload


def _parse_tool_call(tc: dict) -> tuple[str, str, dict]:
    fn = tc.get("function") or {}
    raw_args = fn.get("arguments", "{}")
    if isinstance(raw_args, str):
        try:
            args = json.loads(raw_args) if raw_args.strip() else {}
        except ValueError:
            args = {}
    else:
        args = raw_args or {}
    return fn.get("name", ""), tc.get("id", ""), args


def build_tool_call_response(cfg: dict, tool_call_id: str, scrubbed_value) -> dict:
    """Build tool-result payload matching the active custom API format."""
    if cfg["api_mode"] == "responses":
        return {
            "type": "function_call_output",
            "call_id": tool_call_id,
            "output": str(scrubbed_value),
        }
    return {
        "role": "tool",
        "tool_call_id": tool_call_id,
        "content": str(scrubbed_value),
    }


def _build_chat_messages(system_prompts, user_prompts, inputs, files) -> list[dict]:
    sys_msgs = [
        {"role": "system", "content": str(p)} for p in (system_prompts or ()) if p
    ]
    usr_msgs = [{"role": "user", "content": str(p)} for p in (user_prompts or ()) if p]
    history_msgs, tool_loop_msgs = _split_history_and_tool_loop(inputs)
    file_msgs = _build_file_messages(files)
    return sys_msgs + history_msgs + usr_msgs + file_msgs + tool_loop_msgs


def _build_chat_body(cfg: dict, llm_model: str, messages: list[dict], kwargs: dict):
    body = {"model": cfg["model"] or llm_model, "messages": messages}
    if kwargs.get("temperature") is not None:
        body["temperature"] = kwargs["temperature"]
    if kwargs.get("tools"):
        body["tools"] = _build_tools_payload(kwargs["tools"])
    if kwargs.get("schema"):
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "json_schema",
                "strict": True,
                "schema": kwargs["schema"],
            },
        }
    return body


def _parse_chat_response(response: dict, inputs):
    choices = response.get("choices") or []
    msg = choices[0].get("message") or {} if choices else {}
    tool_calls = msg.get("tool_calls") or []
    content_text = _extract_content_text(msg.get("content"))
    next_inputs = list(inputs)

    if tool_calls:
        to_call = [_parse_tool_call(tc) for tc in tool_calls]
        next_inputs.append(
            {
                "role": "assistant",
                "content": content_text,
                "tool_calls": tool_calls,
            }
        )
        return [], to_call, next_inputs

    if content_text:
        next_inputs.append({"role": "assistant", "content": content_text})
        return [content_text], [], next_inputs
    return [], [], next_inputs


def request_chat_completions(
    svc, cfg: dict, llm_model: str, system_prompts, user_prompts, **kwargs
):
    """Execute one LLM turn against an OpenAI /chat/completions endpoint."""
    inputs = kwargs.get("inputs") or ()
    messages = _build_chat_messages(
        system_prompts, user_prompts, inputs, kwargs.get("files")
    )
    body = _build_chat_body(cfg, llm_model, messages, kwargs)
    response = svc._request(
        method="post",
        base_url=cfg["url"],
        endpoint="/chat/completions",
        headers=_build_headers(cfg),
        body=body,
        timeout=cfg["timeout"],
    )
    return _parse_chat_response(response, inputs)


def request_responses_api(
    svc, cfg: dict, llm_model: str, system_prompts, user_prompts, **kwargs
):
    """Execute one LLM turn against an OpenAI /responses-compatible endpoint."""
    orig_base_url = svc.base_url
    svc.base_url = cfg["url"]
    try:
        return svc._request_llm_openai(
            cfg["model"] or llm_model,
            system_prompts,
            user_prompts,
            tools=kwargs.get("tools"),
            files=kwargs.get("files"),
            schema=kwargs.get("schema"),
            temperature=kwargs.get("temperature", 0.5),
            inputs=kwargs.get("inputs", ()),
            web_grounding=kwargs.get("web_grounding", False),
        )
    finally:
        svc.base_url = orig_base_url


def request_custom_embedding(
    svc, cfg: dict, input_val, dimensions, model, encoding_format, user
):
    """Execute an embeddings request against a custom OpenAI-compatible endpoint."""
    emb_cfg = {
        **cfg,
        "url": cfg.get("embedding_url") or cfg["url"],
        "api_key": cfg.get("embedding_api_key") or cfg["api_key"],
    }
    body = {
        "input": input_val,
        "model": cfg.get("embedding_model") or cfg["model"] or model,
    }
    if dimensions:
        body["dimensions"] = dimensions
    if encoding_format:
        body["encoding_format"] = encoding_format
    if user:
        body["user"] = user
    return svc._request(
        method="post",
        base_url=emb_cfg["url"],
        endpoint="/embeddings",
        headers=_build_headers(emb_cfg),
        body=body,
        timeout=emb_cfg["timeout"],
    )
