# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""OpenAI-compatible custom provider adapter for Odoo 20 native AI."""

import json

import requests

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


def _parse_timeout(raw_value) -> int:
    try:
        timeout = int(raw_value)
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT
    return max(timeout, 1)


def get_custom_provider_config(env) -> dict | None:
    """Return global Settings fallback config when enabled and configured."""
    params = env["ir.config_parameter"].sudo()
    enabled = str(params.get_str(PARAM_ENABLED, "")).lower() in ("true", "1", "yes")
    url = (params.get_str(PARAM_URL) or "").strip().rstrip("/")
    if not enabled or not url:
        return None
    api_mode = (params.get_str(PARAM_API_MODE) or DEFAULT_API_MODE).strip()
    if api_mode not in _VALID_MODES:
        api_mode = DEFAULT_API_MODE
    return {
        "url": url,
        "model": (params.get_str(PARAM_MODEL) or "").strip(),
        "api_key": (params.get_str(PARAM_API_KEY) or "").strip(),
        "api_mode": api_mode,
        "timeout": _parse_timeout(params.get_str(PARAM_TIMEOUT)),
        "use_for_embeddings": False,
        "embedding_url": "",
        "embedding_model": "",
        "embedding_api_key": "",
    }


def _resolve_agent_model(env, agent=None, agent_id: int | None = None):
    if agent is None and agent_id:
        agent = env["ai.agent"].sudo().browse(agent_id).exists()
    if not agent:
        return None
    model_rec = agent.sudo().ai_privacy_custom_model_id
    if not model_rec or not model_rec.active:
        return None
    if model_rec.company_id and model_rec.company_id not in env.companies:
        raise AccessError(
            env._("The selected custom AI model belongs to another company.")
        )
    return model_rec.to_provider_config()


def resolve_custom_provider_config(
    env, agent=None, agent_id: int | None = None
) -> dict | None:
    """Resolve provider config from agent model, company default, or settings."""
    cfg = _resolve_agent_model(env, agent=agent, agent_id=agent_id)
    if cfg:
        return cfg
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
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    return headers


def _http_post_json(url: str, headers: dict, body: dict, timeout: int) -> dict:
    try:
        resp = requests.post(url, headers=headers, json=body, timeout=timeout)
    except requests.exceptions.RequestException as err:
        raise UserError(str(err)) from err
    if resp.status_code >= 400:
        detail = _extract_error_message(resp)
        raise UserError(detail)
    try:
        return resp.json()
    except ValueError as err:
        raise UserError(
            f"Invalid JSON response from custom AI provider: {err}"
        ) from err


def _extract_error_message(resp) -> str:
    try:
        data = resp.json()
        err = data.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if isinstance(err, str):
            return err
    except ValueError:
        pass
    return f"HTTP {resp.status_code}: {resp.text[:300]}"


def _parts_to_text(parts) -> str:
    texts = [
        p.get("text", "")
        for p in (parts or ())
        if isinstance(p, dict) and p.get("type") == "text"
    ]
    return "\n".join(t for t in texts if t)


def _convert_user_message(content) -> list[dict]:
    msgs = []
    text_chunks = []
    image_parts = []
    for part in content or ():
        if not isinstance(part, dict):
            continue
        ptype = part.get("type")
        if ptype == "tool_result":
            msgs.append(
                {
                    "role": "tool",
                    "tool_call_id": str(part.get("tool_call_id", "")),
                    "content": _parts_to_text(part.get("result")),
                }
            )
        elif ptype == "text" and part.get("text"):
            text_chunks.append(str(part["text"]))
        elif ptype == "inline_data" and str(part.get("mimetype", "")).startswith(
            "image/"
        ):
            image_parts.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{part['mimetype']};base64,{part.get('data', '')}"
                    },
                }
            )
    if image_parts:
        combined = (
            [{"type": "text", "text": "\n".join(text_chunks)}] if text_chunks else []
        )
        msgs.append({"role": "user", "content": combined + image_parts})
    elif text_chunks:
        msgs.append({"role": "user", "content": "\n".join(text_chunks)})
    return msgs


def _convert_assistant_message(content) -> dict | None:
    text_chunks = []
    tool_calls = []
    for part in content or ():
        if not isinstance(part, dict):
            continue
        ptype = part.get("type")
        if ptype == "text" and part.get("text"):
            text_chunks.append(str(part["text"]))
        elif ptype == "tool_call":
            tool_calls.append(
                {
                    "id": str(part.get("call_id", "")),
                    "type": "function",
                    "function": {
                        "name": part.get("name", ""),
                        "arguments": json.dumps(
                            part.get("args") or {}, ensure_ascii=False
                        ),
                    },
                }
            )
    if not text_chunks and not tool_calls:
        return None
    msg = {"role": "assistant", "content": "\n".join(text_chunks)}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return msg


def _convert_messages_to_openai(messages, instructions: str) -> list[dict]:
    out = []
    if instructions:
        out.append({"role": "system", "content": str(instructions)})
    for msg in messages or ():
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role == "user":
            out.extend(_convert_user_message(msg.get("content")))
        elif role == "assistant":
            converted = _convert_assistant_message(msg.get("content"))
            if converted:
                out.append(converted)
    return out


def _convert_tools_to_openai(tools) -> list[dict]:
    out = []
    for tool in tools or ():
        if not isinstance(tool, dict) or not tool.get("name"):
            continue
        out.append(
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("instructions") or "",
                    "parameters": tool.get("schema")
                    or {"type": "object", "properties": {}},
                },
            }
        )
    return out


def _parse_tool_args(raw_args) -> dict:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _parse_chat_completion_to_odoo20(data: dict, model_id: str) -> dict:
    choices = data.get("choices") or []
    msg = choices[0].get("message") or {} if choices else {}
    parts = []
    content = msg.get("content")
    if isinstance(content, str) and content:
        parts.append({"type": "text", "text": content})
    elif isinstance(content, list):
        joined = "".join(
            p.get("text", "") for p in content if isinstance(p, dict) and p.get("text")
        )
        if joined:
            parts.append({"type": "text", "text": joined})
    for tc in msg.get("tool_calls") or ():
        fn = tc.get("function") or {}
        parts.append(
            {
                "type": "tool_call",
                "name": fn.get("name", ""),
                "call_id": tc.get("id", ""),
                "args": _parse_tool_args(fn.get("arguments")),
            }
        )
    return {
        "result": {
            "role": "assistant",
            "content": parts,
            "provider_metadata": {"provider": "custom", "model": model_id},
        }
    }


def _parse_responses_to_odoo20(data: dict, model_id: str) -> dict:
    parts = []
    for item in data.get("output") or ():
        if not isinstance(item, dict):
            continue
        itype = item.get("type")
        if itype == "message":
            for block in item.get("content") or ():
                if isinstance(block, dict) and block.get("text"):
                    parts.append({"type": "text", "text": block["text"]})
        elif itype == "function_call":
            parts.append(
                {
                    "type": "tool_call",
                    "name": item.get("name", ""),
                    "call_id": item.get("call_id", ""),
                    "args": _parse_tool_args(item.get("arguments")),
                }
            )
    return {
        "result": {
            "role": "assistant",
            "content": parts,
            "provider_metadata": {"provider": "custom", "model": model_id},
        }
    }


def request_custom_completion(
    cfg: dict,
    messages,
    instructions: str,
    tools=None,
    schema=None,
    timeout: int | None = None,
) -> dict:
    """Call custom OpenAI-compatible provider, return Odoo 20 CompletionResponse."""
    model_id = cfg["model"] or "gpt-4o"
    eff_timeout = timeout or cfg["timeout"]
    headers = _build_headers(cfg)

    if cfg["api_mode"] == "responses":
        body = {
            "model": model_id,
            "input": _convert_messages_to_openai(messages, instructions),
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "name": t["name"],
                    "description": t.get("instructions") or "",
                    "parameters": t.get("schema")
                    or {"type": "object", "properties": {}},
                }
                for t in tools
                if isinstance(t, dict) and t.get("name")
            ]
        if schema:
            body["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": "json_schema",
                    "strict": True,
                    "schema": schema,
                }
            }
        data = _http_post_json(f"{cfg['url']}/responses", headers, body, eff_timeout)
        return _parse_responses_to_odoo20(data, model_id)

    body = {
        "model": model_id,
        "messages": _convert_messages_to_openai(messages, instructions),
    }
    if tools:
        body["tools"] = _convert_tools_to_openai(tools)
    if schema:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "json_schema",
                "strict": True,
                "schema": schema,
            },
        }
    data = _http_post_json(
        f"{cfg['url']}/chat/completions", headers, body, eff_timeout
    )
    return _parse_chat_completion_to_odoo20(data, model_id)


def request_custom_embeddings(cfg: dict, input_items, model: str | None = None) -> dict:
    """Call a custom /embeddings endpoint and return Odoo 20 EmbeddingResponse."""
    emb_cfg = {
        **cfg,
        "url": cfg.get("embedding_url") or cfg["url"],
        "api_key": cfg.get("embedding_api_key") or cfg["api_key"],
    }
    texts = []
    for item in input_items or ():
        if isinstance(item, dict):
            title = item.get("title") or ""
            content = item.get("content") or ""
            texts.append(f"{title}\n{content}".strip() if title else content)
        else:
            texts.append(str(item))
    body = {
        "input": texts,
        "model": (
            cfg.get("embedding_model")
            or cfg["model"]
            or model
            or "text-embedding-3-small"
        ),
    }
    data = _http_post_json(
        f"{emb_cfg['url']}/embeddings",
        _build_headers(emb_cfg),
        body,
        emb_cfg["timeout"],
    )
    rows = sorted(data.get("data") or (), key=lambda d: d.get("index", 0))
    return {"embeddings": [row["embedding"] for row in rows]}
