# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Client of an entity recognition service with the API of Presidio Analyzer."""

import re

import requests

# So that the time each request takes is bounded.
BATCH_SIZE = 32
BATCH_CHARACTERS = 4000
KIND_RE = re.compile(r"[A-Z][A-Z0-9_]{0,30}[A-Z0-9]")


class NerError(Exception):
    """The service could not analyze the texts."""


def analyze(url, texts, *, language, min_score, timeout):
    """Return the list of ``(start, end, kind)`` of each text.

    :raises NerError: if any text could not be analyzed
    """
    result = []
    with requests.Session() as session:
        # Texts must not go through a proxy, nor wherever the service says.
        session.trust_env = False
        for batch in _batches(texts):
            payload = {
                "text": batch,
                "language": language,
                "score_threshold": min_score,
            }
            try:
                response = session.post(
                    f"{url.rstrip('/')}/analyze",
                    json=payload,
                    timeout=timeout,
                    allow_redirects=False,
                )
                if response.status_code != requests.codes.ok:
                    raise NerError(f"HTTP {response.status_code}")
                answers = response.json()
            # ValueError: not a JSON.
            except (requests.RequestException, ValueError) as err:
                # Not the message, which could include the URL or the texts.
                raise NerError(type(err).__name__) from err
            result += _parse(batch, answers)
    return result


def _batches(texts):
    """Yield the texts in batches. A text that is too long has its own."""
    batch = []
    for text in texts:
        size = sum(map(len, batch)) + len(text)
        if batch and (len(batch) == BATCH_SIZE or size > BATCH_CHARACTERS):
            yield batch
            batch = []
        batch.append(text)
    if batch:
        yield batch


def _parse(texts, answers):
    if not isinstance(answers, list) or len(answers) != len(texts):
        raise NerError("unexpected answer")
    if not all(isinstance(entities, list) for entities in answers):
        raise NerError("unexpected answer")
    return [
        [_parse_entity(text, entity) for entity in entities]
        for text, entities in zip(texts, answers, strict=True)
    ]


def _parse_entity(text, entity):
    try:
        start, end, kind = entity["start"], entity["end"], entity["entity_type"]
    except (KeyError, TypeError) as err:
        raise NerError("unexpected answer") from err
    if type(start) is not int or type(end) is not int or not isinstance(kind, str):
        raise NerError("unexpected answer")
    if not 0 <= start < end <= len(text):
        raise NerError("entity out of the text")
    kind = kind.upper()
    # A prefix that is not valid would make a token that cannot be restored.
    return start, end, kind if KIND_RE.fullmatch(kind) else "ENTITY"
