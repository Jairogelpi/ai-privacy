# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Outbound sanitization and inbound restoration patch for Odoo LLMApiService."""

import copy
import json

from .custom_provider import (
    CUSTOM_MODEL_PREFIX,
    build_tool_call_response,
    request_chat_completions,
    request_custom_embedding,
    request_responses_api,
    resolve_custom_provider_config,
    should_use_custom_embedding,
)
from .turn_session import (
    SanitizedStr,
    clear_cursor_turn,
    get_or_create_turn,
    privacy_turn,
)

PRIVACY_SYSTEM_INSTRUCTION = (
    "Personal and sensitive data in prompts, records, and tool outputs has been "
    "replaced with privacy tokens such as [PARTNER_01] or [PERSON_01]. Treat each "
    "token as the real name or value it stands for, and copy it verbatim (including "
    "its square brackets) whenever you refer to it or pass it to a tool. Never "
    "explain, translate, alter, or invent tokens. [REDACTED] indicates withheld data."
)


def _bridge_active(env) -> bool:
    return "ai.privacy.engine" in env and hasattr(
        env["ai.privacy.engine"], "_odoo_ai_bridge_enabled"
    )


def _collect_str_list(items, slots, texts):
    out = list(items or ())
    for idx, text in enumerate(out):
        if isinstance(text, str):
            slots.append((out, idx))
            texts.append(text)
    return out


def _collect_gemini_part(part, slots, texts):
    if not isinstance(part, dict):
        return
    if isinstance(part.get("text"), str):
        slots.append((part, "text"))
        texts.append(part["text"])
    fn_resp = part.get("functionResponse")
    resp_dict = fn_resp.get("response") if isinstance(fn_resp, dict) else None
    if isinstance(resp_dict, dict) and isinstance(resp_dict.get("result"), str):
        slots.append((resp_dict, "result"))
        texts.append(resp_dict["result"])


def _collect_input_item(item, slots, texts):
    if not isinstance(item, dict):
        return
    content = item.get("content")
    if isinstance(content, str):
        slots.append((item, "content"))
        texts.append(content)
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                slots.append((part, "text"))
                texts.append(part["text"])
    if isinstance(item.get("output"), str):
        slots.append((item, "output"))
        texts.append(item["output"])
    for part in item.get("parts") or ():
        _collect_gemini_part(part, slots, texts)


def _collect_files(files, slots, texts):
    if files is None:
        return None
    files_list = copy.deepcopy(list(files))
    for fitem in files_list:
        if (
            isinstance(fitem, dict)
            and fitem.get("mimetype") == "text/plain"
            and isinstance(fitem.get("value"), str)
        ):
            slots.append((fitem, "value"))
            texts.append(fitem["value"])
    return files_list


def _collect_and_scrub_inputs(env, turn, system_prompts, user_prompts, inputs, files):
    """Scrub all outbound prompt strings in one batched engine call."""
    slots: list[tuple[object, object]] = []
    texts: list[str] = []
    sys_list = _collect_str_list(system_prompts, slots, texts)
    usr_list = _collect_str_list(user_prompts, slots, texts)
    inp_list = copy.deepcopy(list(inputs or ()))
    for item in inp_list:
        _collect_input_item(item, slots, texts)
    files_list = _collect_files(files, slots, texts)

    if texts:
        for (container, key), val in zip(
            slots, turn.scrub_texts(env, texts), strict=True
        ):
            container[key] = val

    sys_list.append(SanitizedStr(PRIVACY_SYSTEM_INSTRUCTION))
    return sys_list, usr_list, inp_list, files_list


def _restore_single_response(env, turn, resp, has_schema: bool):
    if not (has_schema and isinstance(resp, str)):
        return turn.restore_text(env, resp)
    try:
        parsed = json.loads(resp, strict=False)
    except ValueError:
        return turn.restore_text(env, resp)
    return json.dumps(turn.restore_structured(env, parsed), ensure_ascii=False)


def _dispatch_llm_call(svc, orig_fn, llm_model, sys_p, usr_p, call_kwargs):
    cfg = resolve_custom_provider_config(svc.env, llm_model)
    svc._ai_privacy_custom_cfg = cfg
    if not cfg:
        return orig_fn(svc, llm_model, sys_p, usr_p, **call_kwargs)
    if cfg["api_mode"] == "responses":
        return request_responses_api(svc, cfg, llm_model, sys_p, usr_p, **call_kwargs)
    return request_chat_completions(svc, cfg, llm_model, sys_p, usr_p, **call_kwargs)


def _run_protected_single_llm(
    svc, orig_fn, llm_model, system_prompts, user_prompts, **kwargs
):
    turn, is_ephemeral = get_or_create_turn(svc.env)
    tools = kwargs.get("tools")
    schema = kwargs.get("schema")
    try:
        sys_p, usr_p, inp_p, files_p = _collect_and_scrub_inputs(
            svc.env,
            turn,
            system_prompts,
            user_prompts,
            kwargs.get("inputs"),
            kwargs.get("files"),
        )
        call_kwargs = {**kwargs, "inputs": inp_p, "files": files_p}
        responses, to_call, next_inputs = _dispatch_llm_call(
            svc, orig_fn, llm_model, sys_p, usr_p, call_kwargs
        )
        restored_calls = [
            (name, cid, turn.restore_structured(svc.env, args))
            for name, cid, args in (to_call or ())
        ]
        restored_resps = [
            _restore_single_response(svc.env, turn, r, bool(schema))
            for r in (responses or ())
        ]
        return restored_resps, restored_calls, next_inputs
    finally:
        if is_ephemeral and not tools:
            clear_cursor_turn(svc.env)


def _scrub_embedding_input(env, input_val):
    with privacy_turn(env) as turn:
        if isinstance(input_val, str):
            return str(turn.scrub_text(env, input_val))
        if isinstance(input_val, list) and all(isinstance(x, str) for x in input_val):
            return [str(s) for s in turn.scrub_texts(env, input_val)]
    return input_val


def _active_custom_cfg(svc):
    cfg = getattr(svc, "_ai_privacy_custom_cfg", None)
    return cfg if cfg is not None else resolve_custom_provider_config(svc.env)


def _wrap_get_api_token(orig_get_token):
    def _get_api_token_with_privacy(self):
        if _bridge_active(self.env) and not getattr(
            self, "_ai_privacy_bypass_custom_token", False
        ):
            cfg = _active_custom_cfg(self)
            if cfg:
                return cfg["api_key"] or "custom"
        return orig_get_token(self)

    return _get_api_token_with_privacy


def _wrap_request_llm(orig_req):
    def request_llm_with_privacy(self, *args, **kwargs):
        if not _bridge_active(self.env):
            return orig_req(self, *args, **kwargs)
        with privacy_turn(self.env):
            return orig_req(self, *args, **kwargs)

    return request_llm_with_privacy


def _wrap_single_llm(orig_single):
    def _request_llm_with_privacy(
        self,
        llm_model,
        system_prompts,
        user_prompts,
        tools=None,
        files=None,
        schema=None,
        temperature=0.5,
        inputs=(),
        web_grounding=False,
    ):
        kw = {
            "tools": tools,
            "files": files,
            "schema": schema,
            "temperature": temperature,
            "inputs": inputs,
            "web_grounding": web_grounding,
        }
        if not _bridge_active(self.env):
            return orig_single(self, llm_model, system_prompts, user_prompts, **kw)
        return _run_protected_single_llm(
            self, orig_single, llm_model, system_prompts, user_prompts, **kw
        )

    return _request_llm_with_privacy


def _wrap_tool_response(orig_tool_resp):
    def _build_tool_call_response_with_privacy(self, tool_call_id, return_value):
        if not _bridge_active(self.env):
            return orig_tool_resp(self, tool_call_id, return_value)
        turn, _ = get_or_create_turn(self.env)
        scrubbed = turn.scrub_text(self.env, str(return_value))
        cfg = _active_custom_cfg(self)
        if cfg:
            return build_tool_call_response(cfg, tool_call_id, scrubbed)
        return orig_tool_resp(self, tool_call_id, scrubbed)

    return _build_tool_call_response_with_privacy


def _wrap_get_embedding(orig_emb):
    def get_embedding_with_privacy(
        self,
        input,
        dimensions,
        model="text-embedding-3-small",
        encoding_format=None,
        user=None,
    ):
        if _bridge_active(self.env):
            input = _scrub_embedding_input(self.env, input)
            cfg = _active_custom_cfg(self)
            if should_use_custom_embedding(cfg):
                return request_custom_embedding(
                    self, cfg, input, dimensions, model, encoding_format, user
                )
        self._ai_privacy_bypass_custom_token = True
        try:
            return orig_emb(
                self,
                input=input,
                dimensions=dimensions,
                model=model,
                encoding_format=encoding_format,
                user=user,
            )
        finally:
            self._ai_privacy_bypass_custom_token = False

    return get_embedding_with_privacy


def _install_provider_lookup_patch():
    try:
        from odoo.addons.ai.utils import llm_providers
    except ImportError:
        return
    if getattr(llm_providers, "_ai_privacy_provider_patched", False):
        return
    orig_get_provider = llm_providers.get_provider

    def _get_provider_with_custom(env, llm_model):
        if isinstance(llm_model, str) and llm_model.startswith(CUSTOM_MODEL_PREFIX):
            return "openai"
        return orig_get_provider(env, llm_model)

    llm_providers.get_provider = _get_provider_with_custom
    llm_providers._ai_privacy_provider_patched = True


def install_llm_patch():
    """Idempotently wrap Odoo 19 Enterprise LLMApiService methods."""
    _install_provider_lookup_patch()
    try:
        from odoo.addons.ai.utils.llm_api_service import LLMApiService
    except ImportError:
        return

    if getattr(LLMApiService, "_ai_privacy_patched", False):
        return

    LLMApiService._get_api_token = _wrap_get_api_token(LLMApiService._get_api_token)
    LLMApiService.request_llm = _wrap_request_llm(LLMApiService.request_llm)
    LLMApiService._request_llm = _wrap_single_llm(LLMApiService._request_llm)
    LLMApiService._build_tool_call_response = _wrap_tool_response(
        LLMApiService._build_tool_call_response
    )
    LLMApiService.get_embedding = _wrap_get_embedding(LLMApiService.get_embedding)
    LLMApiService._ai_privacy_patched = True
