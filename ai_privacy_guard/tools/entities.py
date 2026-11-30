# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Detection of personal data that is not registered anywhere in Odoo.

These are heuristics for Spanish and English. They reduce what a list of known
values misses, but cannot recognize every name: override the engine method
``_detect_entities_batch`` to plug in a language model.
"""

import re
from datetime import date
from itertools import combinations, pairwise

from .folding import fold

# -- Identifiers ----------------------------------------------------------

# The lookbehind only lets a match start where a word does: without it, the
# cost of a long text without spaces would be quadratic.
EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@\w[\w-]*(?:\.\w[\w-]*)+")
IBAN_RE = re.compile(
    r"\b[A-Za-z]{2}\d{2}(?:[ -]?[A-Za-z0-9]{4}){2,7}(?:[ -]?\w{1,3})?\b"
)
CARD_RE = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")
NIF_RE = re.compile(
    r"\b(?:[XYZxyz][ .-]?(?:\d{7}|\d[. ]\d{3}[. ]\d{3})"
    r"|\d{8}|\d{2}[. ]\d{3}[. ]\d{3})[ .-]{0,3}[A-Za-z]\b"
)
CIF_RE = re.compile(r"\b[A-HJNP-SUVWa-hjnp-suvw][ -]?\d{7}[ -]?[\dA-Ja-j]\b")
PHONE_RE = re.compile(
    r"(?<![\w+])(?:"
    # International.
    r"(?:\+|00)\d{1,3}[ .-]?(?:\(?\d{1,4}\)?[ .-]?){2,5}\d{2,4}"
    # North American.
    r"|\(\d{3}\) ?\d{3}[ .-]\d{4}"
    r"|\d{3}[.-]\d{3}[.-]\d{4}"
    # Spanish.
    r"|[6789]\d{2}(?:[ .-]?\d{3}){2}"
    r"|[6789]\d{2}(?:[ .-]?\d{2}){3}"
    r")(?!\w)"
)
# Social security number: province, number and control digits.
SSN_RE = re.compile(r"(?<!\w)\d{2}[ /.-]?\d{7,8}[ /.-]?\d{2}(?!\w)")
PLATE_RE = re.compile(
    r"(?<!\w)(?:\d{4}[ -]?[BCDFGHJKLMNPRSTVWXYZ]{3}"
    # Until 2000.
    r"|[A-Z]{1,2}-\d{4}-[A-Z]{1,2})(?!\w)"
)
# Written like the letters of a plate.
UNITS = frozenset(
    """
    CFM CMS DBM GHZ GRS HZS KGS KHZ KMS KWH LTS MHZ MLS MMS MTS PCS PTS PVP RPM
    """.split()
)
# Not in capitals it could be an amount ("1500 pts"): only next to what it is.
LOWER_PLATE_RE = re.compile(
    r"(?:(?<=matricula )|(?<=matrícula )|(?<=matricula: )|(?<=matrícula: )"
    r"|(?<=coche )|(?<=furgo )|(?<=furgoneta )|(?<=camion )|(?<=camión )"
    r"|(?<=moto )|(?<=vehiculo )|(?<=vehículo ))"
    r"\d{4}[ -]?[bcdfghjklmnprstvwxyz]{3}(?!\w)",
    re.IGNORECASE,
)
PASSPORT_RE = re.compile(
    r"(?:(?<=pasaporte )|(?<=pasaporte: )|(?<=passport )|(?<=passport: ))"
    r"[A-Za-z]{2,3}[ -]?\d{6}(?!\w)",
    re.IGNORECASE,
)
IP_RE = re.compile(
    r"(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)"
    r"(?!\w|\.\d)"
)
# As in the documents of several countries.
DOCUMENT_RE = re.compile(r"(?<!\w)[A-Z]{3}\d{6}(?!\w)")
DATE_RE = re.compile(
    r"(?<![\w/.-])(?:\d{1,2}([/.-])\d{1,2}\1(\d{4})|(\d{4})-\d{2}-\d{2})(?![\w/-])"
)
# Older dates are hardly of anything but births.
BIRTH_MIN_AGE = 14
BIRTH_MAX_AGE = 110
NIF_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"


def _compact(text):
    return re.sub(r"[ ./-]", "", text).upper()


def _is_iban(text):
    code = _compact(text)
    if not (15 <= len(code) <= 34 and code.isascii() and code.isalnum()):
        return False
    number = "".join(str(int(char, 36)) for char in code[4:] + code[:4])
    return int(number) % 97 == 1


def _is_card(text):
    digits = [int(char) for char in reversed(_compact(text))]
    doubled = [sum(divmod(digit * 2, 10)) for digit in digits[1::2]]
    return (sum(digits[::2]) + sum(doubled)) % 10 == 0


def _is_nif(text):
    code = _compact(text)
    if code[0] in "XYZ":
        code = str("XYZ".index(code[0])) + code[1:]
    number = code[:-1]
    return len(number) == 8 and NIF_LETTERS[int(number) % 23] == code[-1]


def _is_ssn(text):
    code = _compact(text)
    number = code[:-2]
    # Short numbers leave no room for the eighth digit.
    if int(code[2:-2]) < 10_000_000:
        number = f"{code[:2]}{int(code[2:-2]):07d}"
    return int(number) % 97 == int(code[-2:]) or int(code[:-2]) % 97 == int(code[-2:])


def _is_old_date(text):
    year = int(text[:4]) if text[:4].isdigit() else int(text[-4:])
    return BIRTH_MIN_AGE <= date.today().year - year <= BIRTH_MAX_AGE


def _is_plate(text):
    return text[-3:] not in UNITS


def _is_cif(text):
    code = _compact(text)
    digits = [int(char) for char in code[1:8]]
    odd = sum(sum(divmod(digit * 2, 10)) for digit in digits[::2])
    control = -(odd + sum(digits[1::2])) % 10
    return code[-1] in (str(control), "JABCDEFGHI"[control])


IDENTIFIERS = (
    ("EMAIL", EMAIL_RE, None),
    ("IBAN", IBAN_RE, _is_iban),
    ("CARD", CARD_RE, _is_card),
    ("VAT", NIF_RE, _is_nif),
    ("VAT", CIF_RE, _is_cif),
    ("SSN", SSN_RE, _is_ssn),
    ("PLATE", PLATE_RE, _is_plate),
    ("PLATE", LOWER_PLATE_RE, None),
    ("PASSPORT", PASSPORT_RE, None),
    ("PASSPORT", DOCUMENT_RE, None),
    ("BIRTH_DATE", DATE_RE, _is_old_date),
    ("IP", IP_RE, None),
    ("PHONE", PHONE_RE, None),
)

LONG_KINDS = ("IBAN", "CARD")
LONG_MIN_LENGTH = 13
# Nobody writes them one digit at a time, and trying every part would be slow.
LONG_MAX_WORDS = 8

# -- Names ----------------------------------------------------------------

_CAPITAL = r"[^\W\d_a-zà-öø-ÿ][\w'’-]*"
# Any space (e.g. a non-breaking one) but a new line.
_SPACE = r"[^\S\n]+"
_LINK = rf"(?:(?:de|del|la|las|los|y|e|van|von|da|dos){_SPACE})"
NAME_SEQUENCE_RE = re.compile(rf"\b{_CAPITAL}(?:{_SPACE}{_LINK}{{0,2}}{_CAPITAL})*")
# Not "y", which would join the names of two people.
NEXT_NAME_RE = re.compile(
    rf"{_SPACE}(?:(?:de|del|la|las|los|van|von|da|dos|ben|el|al){_SPACE}){{0,2}}"
    rf"({_CAPITAL})"
)
# Words of a name, from its given name or title on.
NAME_MAX_WORDS = 6
# Words of the registered names looked for in texts.
CANDIDATE_MAX_WORDS = 5
WORD_RE = re.compile(r"\w[\w'’.&-]*")
_TITLE = (
    r"(?:sr|sra|srta|señor|señora|señorita|senyor|senyora|don|doña|d|dña|dr|dra"
    r"|doctor|doctora|mr|mrs|ms|miss)\.?"
)
TITLE_RE = re.compile(_TITLE, re.IGNORECASE)
AFTER_TITLE_RE = re.compile(rf"\b{_TITLE}{_SPACE}\Z", re.IGNORECASE)
TITLE_MAX_LENGTH = 11
# What is usually followed by the name of somebody.
CUE_RE = re.compile(
    r"\b(?:soy|me\s+llamo|mi\s+nombre\s+es|se\s+llama|dice\s+llamarse|de\s+parte\s+de"
    r"|preguntar?\s+por|firmado:?|fdo\.?:?|att\.?:?|my\s+name\s+is|dear|sóc|em\s+dic"
    r"|estimad[oa]|querid[oa]|apreciad[oa])"
    r"[ ,]*(?:(?:el|la|en|na)\s+)?\Z",
    re.IGNORECASE,
)
CUE_MAX_LENGTH = 30
CLOSING_RE = re.compile(
    r"\b(?:saludos?|gracias|gràcies|salutacions|atentamente|atte|cordialmente"
    r"|abrazos?|besos|bss|regards|thanks|cheers|sincerely)\b[^\n]{0,20}\n\s*\Z",
    re.IGNORECASE,
)
CLOSING_MAX_LENGTH = 60
SIGNATURE_END_RE = re.compile(r"[ \t.]*(?:\n|\Z)")
# Only names that are not also common words or places (Rosa, Victoria...).
GIVEN_NAMES = frozenset(
    """
    aaron adrian adriana agustin aitor alba alberto alejandra alejandro alex
    alexander alfonso alfredo alice alicia alvaro amanda amelia ana andrea andres
    andrew angela anna anthony antonio ariadna arturo beatriz benjamin berta
    brian carla carlos carmen carolina catalina cesar charles christian
    christopher clara claudia cristian cristina cristobal daniel daniela david
    diana diego eduardo elena elizabeth elisa emilia emilio emily emma enrique
    eric erika ernesto esteban esther eugenia eva fabian federico felipe felix
    fernanda fernando francisco gabriel gabriela gemma george gerardo german
    gonzalo gregorio guillermo gustavo hector helena henry hugo ignacio
    ines irene isaac isabel ivan jacob jaime james javier jennifer jessica jesus
    joaquin john jonathan jordi jorge jose joseph juan juana julia julian
    karen kevin laura leonardo lidia lorena lorenzo lucas lucia luis luisa manuel
    manuela marcelo marcos margaret maria mariana mariano mario marta martin
    mateo matthew mauricio miguel michael miriam monica montserrat
    natalia nerea nicolas noelia nuria olga oliver oscar pablo patricia
    patrick paula pedro peter rafael ramiro ramon raquel raul rebeca ricardo
    richard robert roberto rodrigo ruben samuel sandra sara sebastian
    sergio silvia simon sofia sonia stephen steven susana tamara teresa thomas
    tomas valeria vanesa veronica vicente william xavier yolanda
    """.split()
)
NICKNAMES = {
    "alberto": ("beto", "berto"),
    "alejandro": ("alex", "jandro"),
    "antonio": ("toni", "toño"),
    "concepcion": ("concha", "conchi"),
    "consuelo": ("chelo",),
    "cristina": ("cris",),
    "daniel": ("dani",),
    "dolores": ("lola", "loli"),
    "eduardo": ("edu", "lalo"),
    "enrique": ("quique", "kike"),
    "fernando": ("fer", "nando"),
    "francisca": ("paca", "paqui"),
    "francisco": ("paco", "kiko", "curro", "fran", "pancho"),
    "guadalupe": ("lupe",),
    "guillermo": ("guille", "willy"),
    "ignacio": ("nacho",),
    "isabel": ("isa", "chabela"),
    "javier": ("javi",),
    "jesus": ("chus", "chuy"),
    "jose": ("pepe", "pepito"),
    "josefa": ("pepa",),
    "manuel": ("manolo", "manu"),
    "maria": ("mari",),
    "mercedes": ("merche",),
    "michael": ("mike",),
    "miguel": ("migue",),
    "patricia": ("patri",),
    "rafael": ("rafa",),
    "richard": ("dick", "rick"),
    "robert": ("bob", "rob"),
    "roberto": ("rober",),
    "rosario": ("charo",),
    "santiago": ("santi", "yago"),
    "teresa": ("tere", "maite"),
    "thomas": ("tom",),
    "vicente": ("chente",),
    "william": ("bill", "will"),
}
# Words of names and companies that do not identify anybody.
GENERIC_WORDS = frozenset(
    """
    and asesores asociacion asociados banco bar bank centro cliente clientes
    comercial company compania comunidad construcciones consultores consulting
    corporation customer das del des distribuciones empresa empresas espana
    european factory for foundation fundacion gmbh group grupo hermanos hijos
    hotel import export inc industrial industrias industries ingenieria
    instituto international internacional inversiones las limited los ltd media
    nacional online partner partners persona proveedor restaurante san santa
    sea servicios services sistemas slu sociedad solutions soluciones spain
    studio supplier systems tecnologia technologies test the tienda trading
    transportes und van von with world
    """.split()
)


def detect_identifiers(text):
    """Yield the ``(start, end, kind)`` of well-formed personal identifiers."""
    for kind, regex, is_valid in IDENTIFIERS:
        for match in regex.finditer(text):
            if is_valid is None or is_valid(match[0]):
                yield match.start(), match.end(), kind
            elif kind in LONG_KINDS:
                found = _valid_part(match, kind, is_valid)
                if found:
                    yield *found, kind


def _valid_part(match, kind, is_valid):
    """Return the position of the longest valid part of a match, if any.

    Long identifiers may have matched together with the words next to them, such as
    the expiry date of a card.
    """
    words = [word.span() for word in re.finditer(r"[^ -]+", match[0])]
    if len(words) > LONG_MAX_WORDS:
        return None
    parts = [
        (words[first][0], words[last - 1][1])
        for first, last in combinations(range(len(words) + 1), 2)
        # An IBAN starts with its country, which the match already does.
        if not first or kind != "IBAN"
    ]
    for start, end in sorted(parts, key=lambda part: part[0] - part[1]):
        size = len(_compact(match[0][start:end]))
        if size >= LONG_MIN_LENGTH and is_valid(match[0][start:end]):
            return match.start() + start, match.start() + end
    return None


def detect_names(text):
    """Yield the ``(start, end, kind)`` of what is written like a person name."""
    for match in NAME_SEQUENCE_RE.finditer(text):
        before = text[max(match.start() - TITLE_MAX_LENGTH, 0) : match.start()]
        words = [
            (match.start() + word.start(), match.start() + word.end(), word[0])
            for word in re.finditer(r"\S+", match[0])
        ]
        is_announced = bool(AFTER_TITLE_RE.search(before)) or (
            fold(words[0][2]) not in GENERIC_WORDS and _is_announced(text, match)
        )
        for first, last in _name_ranges(words, is_announced):
            yield words[first][0], words[last][1], "PERSON"


def _is_announced(text, match):
    """Return whether what precedes some words says that they are a name."""
    start = match.start()
    if CUE_RE.search(text[max(start - CUE_MAX_LENGTH, 0) : start]):
        return True
    return bool(
        SIGNATURE_END_RE.match(text, match.end())
        and CLOSING_RE.search(text[max(start - CLOSING_MAX_LENGTH, 0) : start])
    )


def extend_name(text, start, end):
    """Return the whole name of which a part was found.

    Models may leave out a surname they have never seen, or half of a word.
    """
    while start and _is_name_char(text[start - 1]) and _is_name_char(text[start]):
        start -= 1
    while end < len(text) and _is_name_char(text[end - 1]) and _is_name_char(text[end]):
        end += 1
    # Among capitals, nothing tells the next word from a surname.
    if text[start:end].isupper() or not any(c.isupper() for c in text[start:end]):
        return start, end
    for _position in range(NAME_MAX_WORDS - len(text[start:end].split())):
        match = NEXT_NAME_RE.match(text, end)
        if not match or match[1].isupper() or fold(match[1]) in GENERIC_WORDS:
            break
        end = match.end()
    return start, end


def _is_name_char(char):
    return char.isalpha() or char in "'’-"


def _name_ranges(words, follows_title):
    """Yield the first and last positions of each name in capitalized words.

    In a title or a text in capitals, names are mixed with ordinary words.
    """
    first, end = (0, NAME_MAX_WORDS) if follows_title else (None, 0)
    for position, (_start, _end, word) in enumerate(words):
        if first is not None and position >= end:
            yield first, position - 1
            first = None
        if fold(word) in GIVEN_NAMES:
            first = position if first is None else first
            end = position + NAME_MAX_WORDS
        elif first is None and TITLE_RE.fullmatch(word) and position + 1 < len(words):
            first, end = position + 1, position + 1 + NAME_MAX_WORDS
    if first is not None:
        yield first, len(words) - 1


def name_candidates(text):
    """Return the folded sequences of words that could be the name of a record."""
    result = set()
    for line in re.split(r"[\n;:!?()]+", fold(text)):
        blocks = [WORD_RE.findall(block) for block in line.split(",")]
        for words in blocks:
            result.update(_windows(words))
        # "Surname, Name", as well as names with a comma ("Acme, Inc.").
        for left, right in pairwise(blocks):
            for left_size in range(1, min(len(left), 3) + 1):
                for right_size in range(1, min(len(right), 2) + 1):
                    surname = " ".join(left[-left_size:])
                    name = " ".join(right[:right_size])
                    result |= {f"{name} {surname}", f"{surname}, {name}"}
    return result | {candidate.rstrip(".") for candidate in result}


def _windows(words):
    for size in range(2, CANDIDATE_MAX_WORDS + 1):
        for start in range(len(words) - size + 1):
            yield " ".join(words[start : start + size])


def name_parts(name):
    """Yield ``(folded word, is_nickname)`` of the words that identify a name."""
    for word in re.findall(r"\w+", fold(name)):
        if len(word) < 3 or not word.isalpha() or word in GENERIC_WORDS:
            continue
        yield word, False
        for nickname in NICKNAMES.get(word, ()):
            yield fold(nickname), True
