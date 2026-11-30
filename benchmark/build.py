"""Build the labelled corpus: ``python benchmark/build.py``.

The texts are made up. Identifiers are generated here, with valid check digits, so
that none is published.
"""

import json
import pathlib
import random
import re

HERE = pathlib.Path(__file__).parent
RNG = random.Random(2026)
NIF_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
CONSONANTS = "BCDFGHJKLMNPRSTVWXYZ"
MARK_RE = re.compile(r"\{(\w):(.*?)\}|(?<![\w.])@([VNCTSLX])\b")
KINDS = {
    "P": "PERSON",
    "A": "ADDRESS",
    "E": "EMAIL",
    "B": "BIRTH_DATE",
    "U": "USERNAME",
    "W": "PASSWORD",
    "H": "HEALTH",
    "I": "IP",
}


def digits(size):
    return "".join(RNG.choice("0123456789") for _ in range(size))


def grouped(text, separator):
    return separator.join(text[i : i + 4] for i in range(0, len(text), 4))


def vat():
    if RNG.random() < 1 / 3:
        position, number = RNG.randrange(3), digits(7)
        return (
            f"{'XYZ'[position]}{number}{NIF_LETTERS[int(f'{position}{number}') % 23]}"
        )
    number = digits(8)
    letter = NIF_LETTERS[int(number) % 23]
    dotted = f"{number[:2]}.{number[2:5]}.{number[5:]}-{letter}"
    return RNG.choice([number + letter, f"{number}-{letter}", dotted])


def iban():
    account = digits(20)
    code = f"ES{98 - int(account + '142800') % 97:02d}{account}"
    return RNG.choice([code, grouped(code, " "), grouped(code, "-")])


def card():
    body = "4" + digits(14)
    for check in "0123456789":
        numbers = [int(char) for char in reversed(body + check)]
        doubled = sum(sum(divmod(2 * number, 10)) for number in numbers[1::2])
        if (sum(numbers[::2]) + doubled) % 10 == 0:
            return RNG.choice([body + check, grouped(body + check, " ")])
    raise AssertionError


def phone():
    number = RNG.choice("679") + digits(8)
    spaced = f"{number[:3]} {number[3:6]} {number[6:]}"
    return RNG.choice([number, spaced, f"+34 {spaced}", spaced.replace(" ", ".")])


def social_security():
    number = f"{RNG.randint(1, 52):02d}{RNG.randint(10**7, 10**8 - 1)}"
    check = f"{int(number) % 97:02d}"
    return RNG.choice([number + check, f"{number[:2]}/{number[2:]}/{check}"])


def plate():
    letters = "".join(RNG.choice(CONSONANTS) for _ in range(3))
    return digits(4) + RNG.choice(["", " "]) + letters


def passport():
    return "".join(RNG.choice("ABCDEFGHX") for _ in range(3)) + digits(6)


GENERATED = {
    "V": ("VAT", vat),
    "N": ("IBAN", iban),
    "C": ("CARD", card),
    "T": ("PHONE", phone),
    "S": ("SSN", social_security),
    "L": ("PLATE", plate),
    "X": ("PASSPORT", passport),
}


def parse(line):
    """Return a text and the ``[start, end, kind]`` of its personal data."""
    line = line.replace("\\n", "\n")
    text, spans, position = "", [], 0
    for match in MARK_RE.finditer(line):
        text += line[position : match.start()]
        position = match.end()
        if match[1]:
            kind, value = KINDS[match[1]], match[2]
        else:
            kind, generate = GENERATED[match[3]]
            value = generate()
        spans.append([len(text), len(text) + len(value), kind])
        text += value
    return {"text": text + line[position:], "spans": spans}


if __name__ == "__main__":
    lines = (HERE / "texts.txt").read_text(encoding="utf-8").splitlines()
    corpus = [parse(line) for line in lines]
    (HERE / "corpus.json").write_text(json.dumps(corpus), encoding="utf-8")
    print(len(corpus), "texts,", sum(len(item["spans"]) for item in corpus), "entities")
