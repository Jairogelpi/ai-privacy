# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Removal of sensitive values from free text."""

import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from operator import itemgetter

from .entities import name_parts
from .folding import fold_key, fold_with_positions
from .token_vault import TOKEN_LIKE_PATTERN

MIN_VALUE_LENGTH = 3
# Shorter values only match whole words ("Ana" must not alter "banana").
WHOLE_WORD_MAX_LENGTH = 5
# Phones, IBANs, VAT numbers... are often written with other separators.
IDENTIFIER_RE = re.compile(r"[\w\s.\-/()+]+")
IDENTIFIER_MIN_DIGITS = 6
# From this size on, a match inside a longer number is no coincidence
# (e.g. the same phone number written with a country code).
IDENTIFIER_UNBOUNDED_DIGITS = 8
SEPARATORS = r"[\s.\-/()]{0,3}"
COUNTRY_CODE_MAX_DIGITS = 3
NATIONAL_NUMBER_MIN_DIGITS = 8

INDEX_SIZE = 3
BRACKET_RE = re.compile(r"[\[\]\\]")
NON_WORD_RE = re.compile(r"[\W_]+")
WORD_RE = re.compile(r"[^\W_]+")

# A shorter part of a name must be capitalized, as it may be a common word.
CASELESS_PART_MIN_LENGTH = 4
# Shorter words are too similar to each other to tell typos apart.
TYPO_MIN_LENGTH = 6


def _compact(folded):
    return NON_WORD_RE.sub("", folded)


def _deletions(word):
    return {word[:i] + word[i + 1 :] for i in range(len(word))}


def is_typo(word, other):
    """Return whether the words differ in one edit or one transposition."""
    if len(word) != len(other):
        short, long = sorted((word, other), key=len)
        return short in _deletions(long)
    diff = [i for i, (a, b) in enumerate(zip(word, other, strict=True)) if a != b]
    if len(diff) != 2:
        return len(diff) == 1
    first, second = diff
    return (
        second == first + 1
        and word[first] == other[second]
        and word[second] == other[first]
    )


class _Value:
    """A sensitive value, ready to be searched in folded text."""

    def __init__(self, folded):
        self.folded = folded
        digits = sum(char.isdigit() for char in folded)
        compact = _compact(folded)
        is_identifier = (
            digits >= IDENTIFIER_MIN_DIGITS
            and digits * 2 >= len(compact)
            and IDENTIFIER_RE.fullmatch(folded)
        )
        if is_identifier:
            optional = 0
            if folded.startswith("+"):
                # International numbers are also written without country code.
                optional = min(
                    COUNTRY_CODE_MAX_DIGITS,
                    max(digits - NATIONAL_NUMBER_MIN_DIGITS, 0),
                )
            # What any occurrence is sure to contain, separators aside.
            self.core = compact[optional:]
            # Its own separators may be others than the usual ones.
            exact = self._words_pattern(folded)
            flexible = self._identifier_pattern(compact, optional, digits)
            self.pattern = f"{exact}|{flexible}"
        else:
            self.core = compact
            self.pattern = self._words_pattern(folded)

    @staticmethod
    def _identifier_pattern(compact, optional, digits):
        pattern = SEPARATORS.join(map(re.escape, compact[optional:]))
        for char in reversed(compact[:optional]):
            pattern = f"(?:{re.escape(char)}{SEPARATORS})?{pattern}"
        if digits < IDENTIFIER_UNBOUNDED_DIGITS:
            pattern = rf"(?<!\d){pattern}(?!\d)"
        return pattern

    @staticmethod
    def _words_pattern(folded):
        pattern = r"\s+".join(map(re.escape, folded.split()))
        if len(folded) <= WHOLE_WORD_MAX_LENGTH:
            start = r"(?<!\w)" if re.match(r"\w", folded) else ""
            end = r"(?!\w)" if re.search(r"\w\Z", folded) else ""
            pattern = f"{start}{pattern}{end}"
        return pattern


class ValueIndex:
    """Find known values in a text.

    Values are indexed by their first characters, so that each text is only
    searched for the few values it may contain. A regex with every value would
    make the cost of a batch quadratic.
    """

    def __init__(self, keys):
        self._index = defaultdict(list)
        # Values with too few letters or digits to be indexed.
        self._unindexed = []
        for key in keys:
            if len(key) < MIN_VALUE_LENGTH:
                continue
            value = _Value(key)
            if len(value.core) >= INDEX_SIZE:
                self._index[value.core[:INDEX_SIZE]].append(value)
            else:
                self._unindexed.append(value)

    def candidates(self, folded):
        """Return the values that may be in the text, longest first."""
        compact = _compact(folded)
        grams = {
            compact[i : i + INDEX_SIZE] for i in range(len(compact) - INDEX_SIZE + 1)
        }
        values = list(self._unindexed)
        for gram in grams & self._index.keys():
            values += [v for v in self._index[gram] if v.core in compact]
        # So that a value wins over another one it contains.
        return sorted(values, key=lambda value: len(value.folded), reverse=True)

    def find(self, folded):
        """Yield ``(start, end, key)``, without key for token look-alikes.

        Both in a single pass: neutralizing first could alter a sensitive value
        that contains brackets, which would then go unnoticed.
        """
        values = self.candidates(folded)
        alternatives = [f"({value.pattern})" for value in values]
        # Token look-alikes come last: their group follows all known values.
        alternatives.append(f"({TOKEN_LIKE_PATTERN})")
        for match in re.finditer("|".join(alternatives), folded):
            position = match.lastindex - 1
            key = values[position].folded if position < len(values) else None
            yield match.start(), match.end(), key


class NameIndex:
    """Find parts of known names, nicknames and typos."""

    def __init__(self, names):
        """:param names: ``(owner, name)`` pairs"""
        self._owners = defaultdict(set)
        # Whether each word must be capitalized to count.
        self._strict = {}
        self._typos = defaultdict(set)
        for owner, name in names:
            for word, is_nickname in name_parts(name):
                self._owners[word].add(owner)
                strict = is_nickname or len(word) < CASELESS_PART_MIN_LENGTH
                self._strict[word] = strict and self._strict.get(word, True)
                if len(word) >= TYPO_MIN_LENGTH:
                    for key in {word, *_deletions(word)}:
                        self._typos[key].add(word)

    def owners(self, word, is_capitalized):
        if word in self._owners:
            accepted = is_capitalized or not self._strict[word]
            return self._owners[word] if accepted else frozenset()
        if not is_capitalized or len(word) < TYPO_MIN_LENGTH:
            return frozenset()
        similar = set()
        for key in {word, *_deletions(word)}:
            similar |= self._typos.get(key, frozenset())
        result = set()
        for known in similar:
            if is_typo(word, known):
                result |= self._owners[known]
        return result

    def find(self, folded, is_capital):
        """Yield ``(start, end, owners)``, joining the words of a same name."""
        current = None
        for match in WORD_RE.finditer(folded):
            owners = self.owners(match[0], is_capital(match.start()))
            if not owners:
                continue
            start = match.start()
            if current and folded[current[1] : start].isspace():
                common = current[2] & owners
                if common:
                    current = (current[0], match.end(), common)
                    continue
            if current:
                yield current
            current = (start, match.end(), owners)
        if current:
            yield current


@dataclass(frozen=True)
class TextSettings:
    """How a text must be scrubbed."""

    # Replace known values. Token look-alikes are always neutralized.
    scan: bool = True
    # Also look for partial names, typos and data that is not registered.
    extended: bool = False
    # Tokens of the identities related to the text, from closest to farthest.
    contexts: tuple = ()
    # ``(model, res_id, field)`` the text comes from, if any.
    sources: tuple = ()


class TextScrubber:
    """Replace sensitive values in text with the tokens of a vault.

    :param detect: function that yields the ``(start, end, kind)`` of other
        personal data in a text
    """

    def __init__(self, vault, placeholder, detect=None):
        self._vault = vault
        self._placeholder = placeholder
        self._detect = detect or (lambda _text: ())
        self._values = ValueIndex({**vault.redacted, **vault.owners})
        self._no_values = ValueIndex(())
        redacted = [(None, key) for key, is_name in vault.redacted.items() if is_name]
        self._names = NameIndex([*vault.names(), *redacted])

    def scrub(self, text, settings):
        folded, positions = fold_with_positions(text)
        if not folded:
            return text
        spans = _Spans(text)
        index = self._values if settings.scan else self._no_values
        for start, end, key in index.find(folded):
            spans.add(
                positions[start],
                positions[end - 1] + 1,
                self._known_replacement(key, settings),
            )
        if settings.scan and settings.extended:
            self._add_extended(text, folded, positions, spans, settings)
        return spans.apply()

    def _add_extended(self, text, folded, positions, spans, settings):
        parts = [
            (positions[start], positions[end - 1] + 1, owners)
            for start, end, owners in self._names.find(
                folded, lambda position: text[positions[position]].isupper()
            )
        ]
        for start, end, kind in self._detect(text):
            # A name whose every word belongs to a known one is not a new name.
            position = bisect_right(parts, start, key=itemgetter(0))
            if not position or parts[position - 1][1] < end:
                spans.add(start, end, self._detected_replacement(kind, settings))
        for start, end, owners in parts:
            spans.add(start, end, self._name_replacement(owners, settings))

    # Replacements are functions of the original text, only called when kept.

    def _known_replacement(self, key, settings):
        if key is None:
            return lambda original: f"({BRACKET_RE.sub('', original).strip()})"
        owners = self._vault.owners.get(key)
        # A reversible token is more useful than a placeholder: let it win.
        if owners:
            # As registered, rather than as typed.
            value = self._vault.value(owners[0], key)
            return lambda _original: self._vault.resolve(
                owners, value, settings.contexts
            )
        return lambda _original: self._placeholder

    def _name_replacement(self, owners, settings):
        tokens = sorted(owner for owner in owners if owner)
        if not tokens:
            return lambda _original: self._placeholder
        return lambda original: self._vault.resolve(tokens, original, settings.contexts)

    def _detected_replacement(self, kind, settings):
        return lambda original: self._vault.issue(
            kind,
            original,
            identity=f"={fold_key(original)}",
            sources=settings.sources,
        )[1]


class _Spans:
    """Non-overlapping replacements of a text. The first ones added win."""

    def __init__(self, text):
        self._text = text
        # Sorted.
        self._spans = []

    def add(self, start, end, replacement):
        """Add a span, or the words of it that are still free."""
        first = bisect_right(self._spans, start, key=itemgetter(0))
        if first and self._spans[first - 1][1] > start:
            first -= 1
        taken = self._spans[first : bisect_left(self._spans, end, key=itemgetter(0))]
        if not taken:
            self._insert(start, end, replacement)
            return
        edges = [start, *(edge for span in taken for edge in span[:2]), end]
        for left, right in list(pairwise(edges))[::2]:
            for word in WORD_RE.finditer(self._text, left, max(left, right)):
                if len(word[0]) >= MIN_VALUE_LENGTH:
                    self._insert(*word.span(), replacement)

    def _insert(self, start, end, replacement):
        position = bisect_right(self._spans, start, key=itemgetter(0))
        self._spans.insert(position, (start, end, replacement))

    def apply(self):
        result = []
        cursor = 0
        for start, end, replacement in self._spans:
            result += [self._text[cursor:start], replacement(self._text[start:end])]
            cursor = end
        return "".join([*result, self._text[cursor:]])
