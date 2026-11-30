# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Reversible mapping between sensitive values and opaque session tokens."""

import re
import secrets

from .folding import fold_key

# Single grammar for everything that could be read back as a token. Outbound
# neutralization and inbound restoration must share it: anything restoration
# accepts but neutralization ignores is an injection vector.
# Underscores and brackets may be escaped, as language models write Markdown.
TOKEN_LIKE_PATTERN = (
    r"\\?\[\s*([A-Za-z](?:[A-Za-z0-9]|\\?_)*?)(?:\\?[ _-])?(\d{1,9})"
    r"(?:(?:\\?[ _-])?([A-Za-z]{1,3}))?\s*\\?\]"
)
TOKEN_LIKE_RE = re.compile(TOKEN_LIKE_PATTERN)

# Factors close to 1 would leave the original amounts recognizable.
SCALE_RANGES = ((0.5, 0.8), (1.25, 2.0))


def _suffix(position):
    """Return the spreadsheet-like letters of a variant: A, B... Z, AA..."""
    letters = ""
    position += 1
    while position:
        position, remainder = divmod(position - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _position(suffix):
    position = 0
    for letter in suffix.upper():
        position = position * 26 + ord(letter) - ord("A") + 1
    return position - 1


class TokenVault:
    """State of a privacy session, independent of how it is persisted.

    A token stands for an identity, e.g. a contact, whose values are the ways
    it is written: ``[PARTNER_01]`` for its name, ``[PARTNER_01_B]`` for its
    label... The AI knows they are the same, and each restores to its own text.
    """

    def __init__(self, data=None):
        data = data or {}
        self._tokens = data.get("tokens") or {}
        self._index = data.get("index") or {}
        self._counters = data.get("counters") or {}
        # Tokens by folded value: several when the value is ambiguous.
        self._owners = data.get("owners") or {}
        # Whether each irreversible value is a name, by folded value.
        self._redacted = data.get("redacted") or {}
        self.scale_factor = data.get("scale_factor") or self._random_scale_factor()

    @staticmethod
    def _random_scale_factor():
        rng = secrets.SystemRandom()
        return rng.uniform(*rng.choice(SCALE_RANGES))

    def to_dict(self):
        return {
            "tokens": self._tokens,
            "index": self._index,
            "counters": self._counters,
            "owners": self._owners,
            "redacted": self._redacted,
            "scale_factor": self.scale_factor,
        }

    # -- Registration -----------------------------------------------------

    def issue(self, prefix, value, *, identity, sources=(), is_name=False):
        """Return the token id and the outbound token of a value.

        :param identity: what the token stands for
        :param sources: ``(model, res_id, field)`` the value can be read from
        :param is_name: whether parts of the value also reveal the identity
        """
        token_id = self._identify(prefix, identity)
        entry = self._tokens[token_id]
        self._add_sources(entry, sources)
        if is_name and value not in entry["names"]:
            entry["names"].append(value)
        owners = self._owners.setdefault(fold_key(value), [])
        if token_id not in owners:
            owners.append(token_id)
        return token_id, self.variant(token_id, value)

    def issue_name(self, prefix, value, *, identity, sources=()):
        """Issue the token of a name that is only looked for word by word.

        Unlike a registered value, it must not be searched inside other data, such
        as an email address.
        """
        token_id = self._identify(prefix, identity)
        entry = self._tokens[token_id]
        self._add_sources(entry, sources)
        if value not in entry["names"]:
            entry["names"].append(value)
        self.variant(token_id, value)

    def _identify(self, prefix, identity):
        """Return the token id of an identity, creating it on first use."""
        index_key = f"{prefix}|{identity}"
        token_id = self._index.get(index_key)
        if not token_id:
            number = self._counters.get(prefix, 0) + 1
            self._counters[prefix] = number
            token_id = f"{prefix}_{number:02d}"
            self._index[index_key] = token_id
            self._tokens[token_id] = {
                "prefix": prefix,
                "sources": [],
                "values": [],
                "names": [],
            }
        return token_id

    @staticmethod
    def _add_sources(entry, sources):
        for source in map(list, sources):
            if source not in entry["sources"]:
                entry["sources"].append(source)

    def variant(self, token_id, value):
        """Return the outbound token that restores to ``value``."""
        values = self._tokens[token_id]["values"]
        key = fold_key(value)
        known = [fold_key(known_value) for known_value in values]
        if key not in known:
            values.append(value)
            known.append(key)
        position = known.index(key)
        return f"[{token_id}_{_suffix(position)}]" if position else f"[{token_id}]"

    def remember_redacted(self, value, is_name=False):
        """Remember an irreversible value so it is scrubbed from free text."""
        key = fold_key(value)
        self._redacted[key] = is_name or self._redacted.get(key, False)

    # -- Lookup -----------------------------------------------------------

    @property
    def redacted(self):
        return self._redacted

    @property
    def owners(self):
        return self._owners

    def names(self):
        """Yield every ``(token_id, name)``."""
        for token_id, entry in self._tokens.items():
            for name in entry["names"]:
                yield token_id, name

    def value(self, token_id, key):
        """Return the value of a token as registered, given its folded key."""
        values = self._tokens[token_id]["values"]
        return next((value for value in values if fold_key(value) == key), key)

    @property
    def token_ids(self):
        return frozenset(self._tokens)

    def resolve(self, token_ids, value, contexts):
        """Return the token for a value that may belong to several identities.

        The identities in the first of the ``contexts`` that has any are
        preferred. If that does not settle it, the result is a token that stands
        for "somebody called like this": stating who would mislead the AI.
        """
        candidates = list(token_ids)
        for context in contexts:
            known = [token_id for token_id in token_ids if token_id in context]
            if known:
                candidates = known
                break
        if len(candidates) == 1:
            return self.variant(candidates[0], value)
        entries = [self._tokens[token_id] for token_id in candidates]
        # Not registered as an owner, which would add to the ambiguity.
        token_id = self._identify(entries[0]["prefix"], f"~{fold_key(value)}")
        for entry in entries:
            self._add_sources(self._tokens[token_id], entry["sources"])
        return self.variant(token_id, value)

    def _entry(self, match):
        """Return the data of the token of a match, if there is such a token."""
        prefix = match[1].replace("\\", "").upper()
        return self._tokens.get(f"{prefix}_{int(match[2]):02d}")

    def sources_in(self, text):
        """Return the sources of every token in a text."""
        entries = map(self._entry, TOKEN_LIKE_RE.finditer(text))
        return {
            tuple(source) for entry in entries if entry for source in entry["sources"]
        }

    def restore(self, text, can_restore):
        """Replace tokens for which ``can_restore(sources)`` is true.

        Return the restored text and the sources of each restored token.
        """
        restored = []

        def _replace(match):
            entry = self._entry(match)
            position = _position(match[3]) if match[3] else 0
            if not entry or position >= len(entry["values"]):
                return match[0]
            if not can_restore(entry["sources"]):
                return match[0]
            restored.append(entry["sources"])
            return entry["values"][position]

        return TOKEN_LIKE_RE.sub(_replace, text), restored
