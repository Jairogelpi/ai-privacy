# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Comparison of text regardless of case, accents and invisible characters."""

import unicodedata


def _fold_char(char):
    decomposed = unicodedata.normalize("NFKD", char.casefold())
    return "".join(
        c for c in decomposed if unicodedata.category(c) not in ("Mn", "Cf")
    ).replace("ı", "i")


def fold_with_positions(text):
    """Return the folded text and the original position of each character."""
    if text.isascii():
        return text.lower(), range(len(text))
    folded = []
    positions = []
    for position, char in enumerate(text):
        for folded_char in _fold_char(char):
            folded.append(folded_char)
            positions.append(position)
    return "".join(folded), positions


def latin_folding_table():
    """Return the accented Latin letters and, in the same order, their folding.

    To fold in SQL, where neither ``unaccent`` nor the locale can be relied on.
    """
    pairs = [(char, _fold_char(char)) for char in map(chr, range(0xC0, 0x180))]
    pairs = [(char, folded) for char, folded in pairs if len(folded) == 1]
    return "".join(char for char, _f in pairs), "".join(f for _char, f in pairs)


def fold(text):
    return fold_with_positions(text)[0]


def fold_key(text):
    """Return the folded text with normalized spaces, to be used as a key."""
    return " ".join(fold(text).split())
