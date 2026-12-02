# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Ephemeral in-memory privacy session management per Odoo AI turn."""

import contextvars
import json
import re
import weakref
from contextlib import contextmanager

from odoo import fields

from odoo.addons.ai_privacy_guard.tools.token_vault import _suffix

CONTEXT_SOURCE = "odoo_ai"

_ACTIVE_TURN: contextvars.ContextVar["TurnState | None"] = contextvars.ContextVar(
    "ai_privacy_guard_ai_turn", default=None
)
_CURSOR_TURNS: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


class SanitizedStr(str):
    """Marker subclass for strings already scrubbed in the active turn."""


def _scope_key(env):
    return (id(env.cr), env.uid, env.company.id)


def _token_regex(known_tokens: set[str]):
    if not known_tokens:
        return None
    ordered = sorted(known_tokens, key=len, reverse=True)
    return re.compile("(" + "|".join(re.escape(tok) for tok in ordered) + ")")


def _split_preserving_tokens(raw: str, token_re, raw_segments: list[str]):
    if not token_re:
        idx = len(raw_segments)
        raw_segments.append(raw)
        return [(False, idx)]
    plan: list[tuple[bool, object]] = []
    for p_i, piece in enumerate(token_re.split(raw)):
        if not piece:
            continue
        if p_i % 2 == 1:
            plan.append((True, piece))
        else:
            idx = len(raw_segments)
            raw_segments.append(piece)
            plan.append((False, idx))
    return plan


def _pending_indices(texts: list[str]) -> list[int]:
    return [
        i
        for i, t in enumerate(texts)
        if t and isinstance(t, str) and not isinstance(t, SanitizedStr)
    ]


def _rebuild_from_plan(plan, scrubbed_segments) -> SanitizedStr:
    return SanitizedStr(
        "".join(v if is_tok else scrubbed_segments[v] for is_tok, v in plan)
    )


def _try_parse_json_container(text: str):
    stripped = text.strip()
    is_json_shape = (stripped.startswith("{") and stripped.endswith("}")) or (
        stripped.startswith("[") and stripped.endswith("]")
    )
    if not is_json_shape:
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict | list) else None


class TurnState:
    """In-memory holder for the privacy session key of one AI interaction.

    The session key never leaves Python memory: PostgreSQL only stores its
    SHA-256 digest and Fernet-encrypted payload via ``ai.privacy.session``.
    """

    def __init__(self, env):
        self.scope = _scope_key(env)
        self.session_key: str | None = None
        self._seeded_actor = False

    def _session_alive(self, env) -> bool:
        if not self.session_key:
            return False
        Session = env["ai.privacy.session"].sudo()
        return bool(
            Session.search_count(
                [
                    ("key_digest", "=", Session._hash_key(self.session_key)),
                    ("user_id", "=", env.uid),
                    ("expire_at", ">", fields.Datetime.now()),
                ],
                limit=1,
            )
        )

    def ensure_session(self, env) -> str:
        if not self._session_alive(env):
            self.session_key = env["ai.privacy.session"]._create_session({})
            self._seeded_actor = False
        if not self._seeded_actor:
            self._seeded_actor = True
            env["ai.privacy.engine"]._odoo_ai_seed_actor(self.session_key)
        return self.session_key

    def issued_tokens(self, env) -> set[str]:
        if not self._session_alive(env):
            self.session_key = None
            self._seeded_actor = False
            return set()
        data = env["ai.privacy.session"]._read_session(self.session_key)
        tokens = {"[REDACTED]"}
        for token_id, entry in (data.get("tokens") or {}).items():
            values = entry.get("values") or []
            if values:
                tokens.add(f"[{token_id}]")
            for pos in range(1, len(values)):
                tokens.add(f"[{token_id}_{_suffix(pos)}]")
        return tokens

    def scrub_texts(self, env, texts: list[str]) -> list[str]:
        """Scrub a batch of strings in one engine pass, preserving issued tokens."""
        if not texts:
            return []
        pending = _pending_indices(texts)
        if not pending:
            return [SanitizedStr(t) if isinstance(t, str) else t for t in texts]

        key = self.ensure_session(env)
        token_re = _token_regex(self.issued_tokens(env))
        raw_segments: list[str] = []
        plans = {
            idx: _split_preserving_tokens(texts[idx], token_re, raw_segments)
            for idx in pending
        }
        scrubbed_segments = (
            env["ai.privacy.engine"]._odoo_ai_sanitize_texts_batch(
                raw_segments, key, context_source=CONTEXT_SOURCE
            )
            if raw_segments
            else []
        )
        out = list(texts)
        for idx, plan in plans.items():
            out[idx] = _rebuild_from_plan(plan, scrubbed_segments)
        return [SanitizedStr(t) if isinstance(t, str) else t for t in out]

    def scrub_text(self, env, text):
        if not text or not isinstance(text, str) or isinstance(text, SanitizedStr):
            return text
        return self.scrub_texts(env, [text])[0]

    def restore_text(self, env, text):
        if not text or not isinstance(text, str) or not self._session_alive(env):
            return text
        return env["ai.privacy.engine"].restore_response(
            text, self.session_key, context_source=CONTEXT_SOURCE
        )

    def restore_structured(self, env, obj):
        """Recursively restore tokens in dicts, lists, and JSON strings."""
        if not self._session_alive(env):
            return obj
        if isinstance(obj, dict):
            return {k: self.restore_structured(env, v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.restore_structured(env, v) for v in obj]
        if isinstance(obj, tuple):
            return tuple(self.restore_structured(env, v) for v in obj)
        if isinstance(obj, str):
            parsed = _try_parse_json_container(obj)
            if parsed is not None:
                return json.dumps(
                    self.restore_structured(env, parsed), ensure_ascii=False
                )
            return self.restore_text(env, obj)
        return obj


def get_or_create_turn(env) -> tuple[TurnState, bool]:
    """Return ``(turn_state, is_ephemeral_cursor_fallback)`` for ``env``."""
    scope = _scope_key(env)
    active = _ACTIVE_TURN.get()
    if active is not None and active.scope == scope:
        return active, False

    by_user = _CURSOR_TURNS.setdefault(env.cr, {})
    user_key = (env.uid, env.company.id)
    turn = by_user.get(user_key)
    if turn is None or turn.scope != scope:
        turn = TurnState(env)
        by_user[user_key] = turn
    return turn, True


def clear_cursor_turn(env):
    """Clear any standalone cursor-level fallback turn once consumed."""
    by_user = _CURSOR_TURNS.get(env.cr)
    if by_user:
        by_user.pop((env.uid, env.company.id), None)


@contextmanager
def privacy_turn(env):
    """Scope an explicit privacy session turn across nested AI calls."""
    scope = _scope_key(env)
    current = _ACTIVE_TURN.get()
    if current is not None and current.scope == scope:
        yield current
        return

    by_user = _CURSOR_TURNS.get(env.cr)
    adopted = by_user.pop((env.uid, env.company.id), None) if by_user else None
    turn = adopted if (adopted and adopted.scope == scope) else TurnState(env)
    token = _ACTIVE_TURN.set(turn)
    try:
        yield turn
    finally:
        _ACTIVE_TURN.reset(token)
        clear_cursor_turn(env)
