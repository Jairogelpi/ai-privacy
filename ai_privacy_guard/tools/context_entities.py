# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Detection of what is only sensitive because of the words around it.

Credentials have no shape of their own, and health data is written with ordinary
words: both are found through a vocabulary, for Spanish, Catalan and English.
"""

import re

from .folding import fold_with_positions

# -- Credentials ----------------------------------------------------------

_SECRET_WORD = (
    r"contrasenas?|contrasenya|contrasinal|pasahitza|passwords?|passwd|passphrase|pwd"
    r"|pass|pin|puk|clave|claves|credenciales"
    r"|codigos?\s+(?:de\s+(?:acceso|la\s+(?:puerta|alarma|caja)|seguridad|entrada)"
    r"|del\s+(?:portal|garaje|portero|candado))"
)
_LOGIN_WORD = r"usuari[oa]|username|user|login"
SECRET_RE = re.compile(rf"(?<!\w)(?:{_SECRET_WORD})(?!\w)")
LOGIN_RE = re.compile(rf"(?<!\w)(?:{_LOGIN_WORD})(?!\w)")
# How far from its keyword a credential is looked for.
CREDENTIAL_WINDOW = 60
CREDENTIAL_TOKEN_RE = re.compile(r"[^\s,;:()\"'«»<>\[\]]+")
CREDENTIAL_EDGES = ".,¿¡?"
# What says that the next word is a credential, even if it is an ordinary one.
ASSIGNMENT_RE = re.compile(r"\s*(?:[:=]|(?:es|is|és)\s)\s*")
CREDENTIAL_MIN_LENGTH = 4
NOT_CREDENTIALS = frozenset(
    "de del el la los las que para muy una un the not el otra otro temporal".split()
)


def _is_credential(word, *, is_secret):
    if len(word) < CREDENTIAL_MIN_LENGTH:
        return False
    digits = sum(char.isdigit() for char in word)
    letters = sum(char.isalpha() for char in word)
    symbols = len(word) - digits - letters
    if is_secret:
        return bool(digits and (letters or symbols)) or digits == len(word)
    return bool(letters and (digits or "_" in word or "." in word))


def _find_credential(text, start, *, is_secret, is_assigned):
    """Return the position of the credential that follows its keyword, if any."""
    end = min(start + CREDENTIAL_WINDOW, len(text))
    newline = text.find("\n", start, end)
    # "Password:" may be alone in its line.
    if newline != -1 and text[start:newline].strip(" :=-"):
        end = newline
    for match in CREDENTIAL_TOKEN_RE.finditer(text, start, end):
        # Not cut by the end of the window.
        match = CREDENTIAL_TOKEN_RE.match(text, match.start())
        first = match.start()
        word = match[0].rstrip(CREDENTIAL_EDGES)
        if _is_credential(word, is_secret=is_secret):
            return first, first + len(word)
        if SECRET_RE.fullmatch(word) or LOGIN_RE.fullmatch(word):
            return None
    if not is_assigned:
        return None
    assignment = ASSIGNMENT_RE.match(text, start)
    match = assignment and CREDENTIAL_TOKEN_RE.match(text, assignment.end())
    if not match:
        return None
    word = match[0].rstrip(CREDENTIAL_EDGES)
    if len(word) < CREDENTIAL_MIN_LENGTH or word in NOT_CREDENTIALS:
        return None
    return match.start(), match.start() + len(word)


def _detect_credentials(folded):
    for regex, kind in ((SECRET_RE, "PASSWORD"), (LOGIN_RE, "USERNAME")):
        is_secret = kind == "PASSWORD"
        for match in regex.finditer(folded):
            # "Clave" is also the key of anything.
            is_assigned = is_secret and not match[0].startswith(("clave", "codigo"))
            found = _find_credential(
                folded, match.end(), is_secret=is_secret, is_assigned=is_assigned
            )
            if found:
                yield *found, kind


# -- Health ---------------------------------------------------------------

_ARTICLE = r"(?:(?:el|la|los|las|un|una|l|al|the|a)\s+)?"
_WHAT = rf"{_ARTICLE}\w+(?:\s+(?:de|del)\s+(?:la\s+|los\s+|las\s+)?\w+)?"
_CONDITIONS = r"""
    embaraz\w+|embarassa\w+|pregnan\w+|prenada|aborto|abortado|cesarea|menopausia
    |preeclampsia
    |diabet\w+|cancer\w*|tumor\w*|oncolog\w+|quimioterapia|radioterapia|leucemia
    |linfoma|melanoma|carcinoma|metastasis|quimio|chemotherapy
    |asma|asmatic[oa]|asthma\w*|epilep\w+|alzheimer|parkinson|demencia|dementia
    |ictus|infart\w+|stroke|hipertens\w+|hipotens\w+|hypertension|colesterol|anemi\w+
    |celiac\w+|crohn|vih|hiv|seropositiv[oa]|sifilis|hepatitis|tuberculosis|covid\w*
    |coronavirus|gripe|flu|gripad[oa]|neumonia|bronquitis|gastroenteritis|varicela
    |sarampion|herpes|ebola
    |depresion|depresiv[oa]s?|deprimid[oa]|depression|ansiedad|ansietat|anxiety
    |ansiolitic\w+|antidepresiv\w+|antipsicotic\w+|bipolar|esquizofreni\w+
    |esquizofrenic[oa]|autis\w+|asperger|tdah|adhd|anorexia|anorexic[oa]|bulimi\w+
    |suicid\w+|psiquiatr\w+|psicotic[oa]|burnout
    |alcoholic[oa]|alcoholismo|drogadict\w+|ludopat\w+|toxicoman\w+
    |lumbago|lumbalgia|ciatica|hernias?|escoliosis|artrosis|artritis|osteoporosis
    |fibromialgia|esguinces?|luxacion\w*|tendinitis|contracturas?|fracturad[oa]
    |migranas?|migraine\w*|vertigos?|cataratas|glaucoma|sordera|ceguera|tetrapleji\w+
    |parapleji\w+|esclerosis|lupus|psoriasis|obesidad|endometriosis|apendicitis
    |trasplant\w+|dialisis|marcapasos|minusvali\w+|minusvalid[oa]|discapacita\w+
    |sintrom|insulina|metadona|ibuprofeno|paracetamol|omeprazol|enantyum|nolotil
    |orfidal|lexatin|prozac|lorazepam|\w+azepam|\w+statina
    |\w{3,}(?:algia|itis|opatia|ectomia|plejia|emia)
"""
# Words with the ending of a disease that are not.
NOT_CONDITIONS = frozenset(
    """
    academia bohemia epidemia gratis nostalgia pandemia polemia premia toponemia
    simpatia alquemia graffitis grafitis
    """.split()
)
_PHRASES = rf"""
    (?:fractura|rotura|lesion|quemaduras?|dolor(?:es)?|problemas?|operacion|cirugia
      |protesis|operad[oa]|operar(?:se|le)?|intervenid[oa])\s+(?:de|del|en)\s+{_ARTICLE}
      (?:rodillas?|caderas?|espalda|hombros?|munecas?|tobillos?|pie|pies|piernas?
        |brazos?|manos?|dedos?|cuello|cabeza|corazon|rinon(?:es)?|higado|pulmon(?:es)?
        |estomago|vesicula|apendice|prostata|pecho|mama|utero|ovarios?|ojos?|vista
        |cataratas|columna|lumbares|menisco|ligamentos?|tibia|perone|femur|clavicula
        |costillas?|salud|tiroides|colon)(?:\s+(?:derech|izquierd)[oa]s?)?
    |(?:ataques?|crisis|brotes?)\s+(?:de\s+)?(?:panico|ansiedad|nervios|corazon
      |epileptic[oa]s?|psicotic[oa]s?)
    |panic\s+attacks?|heart\s+attack|broken\s+(?:arm|leg|wrist|hip|ankle)
    |silla\s+de\s+ruedas|fecundacion\s+in\s+vitro|reproduccion\s+asistida
    |baja\s+(?:maternal|por\s+maternidad|por\s+enfermedad)
    |(?:grado\s+de\s+)?discapacidad(?:\s+(?:del?\s+)?\d+\s*%)?
    |(?:alergi\w+|intoleran\w+|allergic|intolerant|al[·.]?lergi\w+)
      (?:\s*(?::|(?:a|al|to)\s)\s*{_WHAT})?
    |(?:diagnosticad[oa]|enferm[oa]|diagnosed|afectad[oa]\s+(?:por|de)\s+un)\s+
      (?:de|con|with|por)\s+{_WHAT}
    |(?:padece|padecia|padezco|suffers\s+from)\s+(?:de\s+)?{_WHAT}
    |(?:tratamiento|medicacion|pastillas)\s+(?:para|contra|de)\s+{_WHAT}
"""
HEALTH_RE = re.compile(rf"(?<!\w)(?:{_PHRASES}|{_CONDITIONS})(?!\w)", re.VERBOSE)
# What adds detail to a condition.
HEALTH_DETAIL_RE = re.compile(
    r"\s+(?:de\s+\w+\s+(?:meses|semanas|mesos|setmanas)|\d+\s+(?:months|weeks)"
    r"|(?:moderad|grav|lev|aguda?|cronic|sever)\w*"
    r"|discal(?:es)?|cervical(?:es)?|lumbar(?:es)?|tipo\s+\w{1,2})(?!\w)"
)


def _detect_health(folded):
    for match in HEALTH_RE.finditer(folded):
        if match[0] in NOT_CONDITIONS:
            continue
        detail = HEALTH_DETAIL_RE.match(folded, match.end())
        yield match.start(), detail.end() if detail else match.end(), "HEALTH"


def detect_in_context(text):
    """Yield the ``(start, end, kind)`` of credentials and health data."""
    folded, positions = fold_with_positions(text)
    for detect in (_detect_credentials, _detect_health):
        for start, end, kind in detect(folded):
            yield positions[start], positions[end - 1] + 1, kind
