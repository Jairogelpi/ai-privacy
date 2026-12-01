# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Per-turn and in-RAM scoped privacy session state for Odoo 20 AI and MCP."""

from collections import OrderedDict
from contextlib import contextmanager
import re
import threading

from odoo.exceptions import AccessError, UserError

CONTEXT_SOURCE_AI = "odoo_ai"
CONTEXT_SOURCE_MCP = "odoo_mcp"
_TOKEN_RE = re.compile(r"\[[A-Z][A-Z0-9_]*_\d+(?:_[A-Z]+)?\]|\[REDACTED\]")
_MAX_RAM_KEYS = 2048
_RAM_LOCK = threading.Lock()
_RAM_SESSION_KEYS: OrderedDict[tuple[str, str], str] = OrderedDict()


class SanitizedStr(str):
    """String already processed by ai_privacy_guard in the active turn."""


def _ram_get(dbname: str, scope_key: str) -> str | None:
    with _RAM_LOCK:
        val = _RAM_SESSION_KEYS.get((dbname, scope_key))
        if val is not None:
            _RAM_SESSION_KEYS.move_to_end((dbname, scope_key))
        return val


def _ram_set(dbname: str, scope_key: str, session_key: str) -> None:
    with _RAM_LOCK:
        _RAM_SESSION_KEYS[(dbname, scope_key)] = session_key
        _RAM_SESSION_KEYS.move_to_end((dbname, scope_key))
        while len(_RAM_SESSION_KEYS) > _MAX_RAM_KEYS:
            _RAM_SESSION_KEYS.popitem(last=False)


def _split_preserving_tokens(text: str) -> tuple[list[str], list[str]]:
    """Split text into alternating literal segments and already-issued tokens."""
    segments: list[str] = []
    tokens: list[str] = []
    last = 0
    for match in _TOKEN_RE.finditer(text):
        segments.append(text[last : match.start()])
        tokens.append(match.group(0))
        last = match.end()
    segments.append(text[last:])
    return segments, tokens


class TurnState:
    """In-memory privacy state for one Odoo AI / MCP interaction."""

    def __init__(
        self,
        session_key: str | None = None,
        context_source: str = CONTEXT_SOURCE_AI,
        is_scoped: bool = False,
    ):
        self.session_key: str | None = session_key
        self.context_source: str = context_source
        self.is_scoped: bool = is_scoped
        self._actor_seeded: bool = False

    def _session_alive(self, env) -> bool:
        if not self.session_key:
            return False
        Session = env["ai.privacy.session"]
        digest = Session._hash_key(self.session_key)
        return bool(Session.sudo().search_count([("key_digest", "=", digest)]))

    def ensure_session(self, env) -> str:
        """Create (or recreate if expired/rolled back) an encrypted vault."""
        if not self._session_alive(env):
            self.session_key = env["ai.privacy.session"]._create_session({})
            self._actor_seeded = False
        if not self._actor_seeded:
            self._actor_seeded = True
            env["ai.privacy.engine"]._odoo_ai_seed_actor(
                self.session_key, self.context_source
            )
        return self.session_key

    def scrub_texts(self, env, texts: list[str]) -> list[SanitizedStr]:
        """Scrub a batch of outbound strings while preserving existing tokens."""
        result: list[SanitizedStr | None] = [None] * len(texts)
        pending_parts: list[tuple[int, list[str], list[str]]] = []
        flat_segments: list[str] = []

        for idx, text in enumerate(texts):
            if not text or isinstance(text, SanitizedStr):
                result[idx] = SanitizedStr(text or "")
                continue
            segments, tokens = _split_preserving_tokens(text)
            pending_parts.append((idx, segments, tokens))
            flat_segments.extend(seg for seg in segments if seg)

        if flat_segments:
            key = self.ensure_session(env)
            scrubbed_flat = env["ai.privacy.engine"]._odoo_ai_sanitize_texts_batch(
                flat_segments, key, self.context_source
            )
            flat_iter = iter(scrubbed_flat)
            for idx, segments, tokens in pending_parts:
                rebuilt = []
                for pos, seg in enumerate(segments):
                    rebuilt.append(next(flat_iter) if seg else "")
                    if pos < len(tokens):
                        rebuilt.append(tokens[pos])
                result[idx] = SanitizedStr("".join(rebuilt))
        else:
            for idx, segments, tokens in pending_parts:
                rebuilt = []
                for pos, seg in enumerate(segments):
                    rebuilt.append(seg)
                    if pos < len(tokens):
                        rebuilt.append(tokens[pos])
                result[idx] = SanitizedStr("".join(rebuilt))

        return [r if r is not None else SanitizedStr("") for r in result]

    def scrub_text(self, env, text: str) -> SanitizedStr:
        if not text or isinstance(text, SanitizedStr):
            return SanitizedStr(text or "")
        return self.scrub_texts(env, [text])[0]

    def restore_text(self, env, text: str) -> str:
        if not text or not isinstance(text, str) or not self._session_alive(env):
            return text
        if "[" not in text:
            return text
        try:
            return env["ai.privacy.engine"].restore_response(
                text,
                self.session_key,
                context_source=self.context_source,
            )
        except (AccessError, UserError):
            return text

    def restore_structured(self, env, value):
        """Recursively restore tokens inside parsed JSON dicts/lists."""
        if not self._session_alive(env):
            return value
        if isinstance(value, str):
            return self.restore_text(env, value)
        if isinstance(value, list):
            return [self.restore_structured(env, item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.restore_structured(env, item) for item in value)
        if isinstance(value, dict):
            return {
                k: self.restore_structured(env, v) for k, v in value.items()
            }
        return value


def _cursor_key(env) -> tuple[int, int]:
    return (id(env.cr), env.uid)


def _turn_map(env) -> dict:
    turns = getattr(env.cr, "_ai_privacy_turns", None)
    if turns is None:
        turns = {}
        env.cr._ai_privacy_turns = turns
    return turns


def has_active_turn(env) -> bool:
    turn = _turn_map(env).get(_cursor_key(env))
    return bool(turn and turn.is_scoped)


def get_or_create_turn(env, context_source: str = CONTEXT_SOURCE_AI):
    """Return (TurnState, is_ephemeral) bound to the current cursor & user."""
    key = _cursor_key(env)
    turns = _turn_map(env)
    turn = turns.get(key)
    if turn is not None:
        return turn, False
    turn = TurnState(context_source=context_source, is_scoped=False)
    turns[key] = turn
    return turn, True


def clear_cursor_turn(env) -> None:
    _turn_map(env).pop(_cursor_key(env), None)


@contextmanager
def privacy_turn(env, context_source: str = CONTEXT_SOURCE_AI):
    """Context manager scoping one TurnState to the active cursor & user."""
    key = _cursor_key(env)
    turns = _turn_map(env)
    existing = turns.get(key)
    if existing is not None and existing.is_scoped:
        yield existing
        return
    inherited_key = (
        existing.session_key
        if (
            existing is not None
            and existing.context_source == context_source
            and existing._session_alive(env)
        )
        else None
    )
    turn = TurnState(
        session_key=inherited_key, context_source=context_source, is_scoped=True
    )
    if inherited_key:
        turn._actor_seeded = existing._actor_seeded
    turns[key] = turn
    try:
        yield turn
    finally:
        if turns.get(key) is turn:
            turns.pop(key, None)


@contextmanager
def scoped_privacy_turn(env, scope_key: str, context_source: str = CONTEXT_SOURCE_AI):
    """Context manager reusing a RAM-only session_key across transactions."""
    key = _cursor_key(env)
    turns = _turn_map(env)
    existing = turns.get(key)
    if existing is not None and existing.is_scoped:
        yield existing
        return
    dbname = env.cr.dbname
    saved_key = _ram_get(dbname, scope_key)
    turn = TurnState(
        session_key=saved_key, context_source=context_source, is_scoped=True
    )
    turns[key] = turn
    try:
        yield turn
    finally:
        if turn.session_key:
            _ram_set(dbname, scope_key, turn.session_key)
        if turns.get(key) is turn:
            turns.pop(key, None)
