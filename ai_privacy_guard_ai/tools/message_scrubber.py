# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Outbound scrubbing and inbound restoration for Odoo 20 AI message parts."""

import copy
import json

from .turn_session import SanitizedStr

PRIVACY_SYSTEM_INSTRUCTION = (
    "Personal and sensitive data in prompts, records, and tool outputs has been "
    "replaced with privacy tokens such as [PARTNER_01] or [PERSON_01]. Treat each "
    "token as the real name or value it stands for, and copy it verbatim (including "
    "its square brackets) whenever you refer to it or pass it to a tool. Never "
    "explain, translate, alter, or invent tokens. [REDACTED] indicates withheld data."
)


def _collect_part(part, slots, texts):
    if not isinstance(part, dict):
        return
    ptype = part.get("type")
    if ptype == "text" and isinstance(part.get("text"), str):
        slots.append((part, "text"))
        texts.append(part["text"])
    elif ptype == "tool_result":
        for sub in part.get("result") or ():
            _collect_part(sub, slots, texts)
    elif ptype == "tool_call" and isinstance(part.get("args"), dict):
        _collect_nested_strings(part["args"], slots, texts)


def _collect_nested_strings(container, slots, texts):
    if isinstance(container, dict):
        for k, v in container.items():
            if isinstance(v, str):
                slots.append((container, k))
                texts.append(v)
            elif isinstance(v, dict | list):
                _collect_nested_strings(v, slots, texts)
    elif isinstance(container, list):
        for idx, item in enumerate(container):
            if isinstance(item, str):
                slots.append((container, idx))
                texts.append(item)
            elif isinstance(item, dict | list):
                _collect_nested_strings(item, slots, texts)


def scrub_completion_payload(env, turn, messages, instructions):
    """Scrub all outbound strings in Odoo 20 messages and instructions."""
    msgs = copy.deepcopy(list(messages or ()))
    slots: list[tuple[object, object]] = []
    texts: list[str] = []

    for msg in msgs:
        if not isinstance(msg, dict):
            continue
        for part in msg.get("content") or ():
            _collect_part(part, slots, texts)

    instr_box = [instructions or ""]
    if isinstance(instr_box[0], str) and instr_box[0]:
        slots.append((instr_box, 0))
        texts.append(instr_box[0])

    if texts:
        for (container, key), val in zip(
            slots, turn.scrub_texts(env, texts), strict=True
        ):
            container[key] = str(val)

    scrubbed_instr = instr_box[0]
    if PRIVACY_SYSTEM_INSTRUCTION not in scrubbed_instr:
        scrubbed_instr = (
            f"{scrubbed_instr}\n\n{PRIVACY_SYSTEM_INSTRUCTION}"
            if scrubbed_instr
            else PRIVACY_SYSTEM_INSTRUCTION
        )
    return msgs, SanitizedStr(scrubbed_instr)


def scrub_structured_value(env, turn, value):
    """Scrub all strings inside an arbitrary JSON-compatible structure."""
    copied = copy.deepcopy(value)
    if isinstance(copied, str):
        return str(turn.scrub_text(env, copied))
    slots: list[tuple[object, object]] = []
    texts: list[str] = []
    _collect_nested_strings(copied, slots, texts)
    if texts:
        for (container, key), val in zip(
            slots, turn.scrub_texts(env, texts), strict=True
        ):
            container[key] = str(val)
    return copied


def _restore_text_value(env, turn, text: str, has_schema: bool) -> str:
    if not (has_schema and isinstance(text, str)):
        return turn.restore_text(env, text)
    try:
        parsed = json.loads(text, strict=False)
    except ValueError:
        return turn.restore_text(env, text)
    return json.dumps(turn.restore_structured(env, parsed), ensure_ascii=False)


def restore_assistant_message(env, turn, message: dict, has_schema: bool = False):
    """Restore privacy tokens in an Odoo 20 AssistantMessage dict."""
    if not isinstance(message, dict):
        return message
    restored = copy.deepcopy(message)
    for part in restored.get("content") or ():
        if not isinstance(part, dict):
            continue
        ptype = part.get("type")
        if ptype == "text" and isinstance(part.get("text"), str):
            part["text"] = _restore_text_value(env, turn, part["text"], has_schema)
        elif ptype == "tool_call" and "args" in part:
            part["args"] = turn.restore_structured(env, part["args"])
    return restored
