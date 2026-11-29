# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Entity recognition with the API of Presidio Analyzer, based on GLiNER."""

import hashlib
import re
import threading
from collections import OrderedDict

from flask import Flask, jsonify, request

MODEL = "urchade/gliner_multi_pii-v1"
REVISION = "1fcf13e85f4eef5394e1fcd406cf2ca9ea82351d"
LABELS = {
    "person": "PERSON",
    "first name": "PERSON",
    "last name": "PERSON",
    "street address": "ADDRESS",
    "date of birth": "BIRTH_DATE",
    "passport number": "PASSPORT",
    "social security number": "SSN",
    "license plate number": "PLATE",
    "ip address": "IP",
    "password": "PASSWORD",
    "username": "USERNAME",
    "medical condition": "HEALTH",
}
DEFAULT_THRESHOLD = 0.5
MAX_TEXTS = 64
BATCH_SIZE = 8
# The model ignores what exceeds its window: long texts are cut in chunks, which
# overlap so that no entity is cut in two.
CHUNK_WORDS = 150
OVERLAP_WORDS = 25
# The same texts are sent again and again in a conversation.
CACHE_SIZE = 5000
# As the model counts them: punctuation marks are words too.
WORD_RE = re.compile(r"\w+(?:[-_]\w+)*|\S")


def load_model():
    from gliner import GLiNER

    return GLiNER.from_pretrained(MODEL, revision=REVISION)


def split_chunks(text):
    """Return the ``(offset, chunk)`` of a text."""
    words = [match.span() for match in WORD_RE.finditer(text)]
    chunks = []
    for first in range(0, len(words), CHUNK_WORDS - OVERLAP_WORDS):
        last = min(first + CHUNK_WORDS, len(words)) - 1
        start = words[first][0]
        chunks.append((start, text[start : words[last][1]]))
        if last == len(words) - 1:
            break
    return chunks


def merge(entities):
    """Return the entities without those that overlap a better one."""
    result = []
    for entity in sorted(entities, key=lambda e: (-e["score"], e["start"])):
        if all(
            entity["end"] <= other["start"] or entity["start"] >= other["end"]
            for other in result
        ):
            result.append(entity)
    return sorted(result, key=lambda e: e["start"])


def analyze(model, texts, threshold):
    chunks = [
        (position, offset, chunk)
        for position, text in enumerate(texts)
        for offset, chunk in split_chunks(text)
    ]
    result = [[] for _text in texts]
    # Of similar size, so that little padding is needed.
    chunks.sort(key=lambda item: len(item[2]))
    for first in range(0, len(chunks), BATCH_SIZE):
        batch = chunks[first : first + BATCH_SIZE]
        found = model.inference(
            [chunk for _position, _offset, chunk in batch],
            list(LABELS),
            threshold=threshold,
            batch_size=BATCH_SIZE,
        )
        for (position, offset, _chunk), entities in zip(batch, found, strict=True):
            result[position] += [
                {
                    "entity_type": LABELS[entity["label"]],
                    "start": offset + entity["start"],
                    "end": offset + entity["end"],
                    "score": float(entity["score"]),
                }
                for entity in entities
            ]
    return [merge(entities) for entities in result]


class CachedAnalyzer:
    """Remember the positions found in each text, but not the text itself."""

    def __init__(self, model):
        self._model = model
        self._cache = OrderedDict()
        # The model already uses every core.
        self._lock = threading.Lock()

    def analyze(self, texts, threshold):
        keys = {
            text: (hashlib.sha256(text.encode()).digest(), threshold) for text in texts
        }
        with self._lock:
            found = {
                text: self._cache[key]
                for text, key in keys.items()
                if key in self._cache
            }
            missing = [text for text in keys if text not in found]
            found.update(
                zip(missing, analyze(self._model, missing, threshold), strict=True)
            )
            for text, key in keys.items():
                self._cache[key] = found[text]
                self._cache.move_to_end(key)
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return [found[text] for text in texts]


def create_app(model=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
    analyzer = CachedAnalyzer(model or load_model())

    @app.get("/health")
    def health():
        return "OK"

    @app.post("/analyze")
    def post_analyze():
        data = request.get_json()
        texts = data.get("text") if isinstance(data, dict) else None
        single = isinstance(texts, str)
        texts = [texts] if single else texts
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            return jsonify(error="text must be a string or a list of them"), 400
        if len(texts) > MAX_TEXTS:
            return jsonify(error="too many texts"), 413
        threshold = data.get("score_threshold", DEFAULT_THRESHOLD)
        if type(threshold) not in (int, float) or not 0 <= threshold <= 1:
            return jsonify(error="score_threshold must be between 0 and 1"), 400
        result = analyzer.analyze(texts, threshold)
        return jsonify(result[0] if single else result)

    return app
