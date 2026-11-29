# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Run with ``python -m unittest``. It needs Flask, but not the model."""

import unittest
import unittest.mock

import server


class FakeModel:
    def __init__(self):
        self.seen = []

    def inference(self, texts, labels, threshold, batch_size):
        self.seen += texts
        return [
            [
                {"label": "person", "start": i, "end": i + 5, "score": 0.9}
                for i in range(len(text))
                if text.startswith("Priya", i)
            ]
            for text in texts
        ]


class TestServer(unittest.TestCase):
    def setUp(self):
        self.model = FakeModel()
        self.client = server.create_app(self.model).test_client()

    def _analyze(self, text, **kwargs):
        return self.client.post("/analyze", json={"text": text, **kwargs})

    def test_single_and_list(self):
        single = self._analyze("Ask Priya").json
        self.assertEqual([(e["start"], e["end"]) for e in single], [(4, 9)])
        self.assertEqual(self._analyze(["x", "Ask Priya"]).json, [[], single])
        self.assertEqual(self._analyze([""]).json, [[]])

    def test_cache(self):
        first = self._analyze(["Ask Priya", "Ask Priya", "other"]).json
        self.assertEqual(self._analyze(["other", "Ask Priya"]).json, first[:0:-1])
        self.assertEqual(sorted(self.model.seen), ["Ask Priya", "other"])
        # A different threshold is a different question.
        self._analyze(["other"], score_threshold=0.9)
        self.assertEqual(len(self.model.seen), 3)

    def test_cache_is_bounded(self):
        with unittest.mock.patch.object(server, "CACHE_SIZE", 2):
            for text in ("a", "b", "a", "c", "a", "b"):
                self._analyze(text)
        self.assertEqual(self.model.seen, ["a", "b", "c", "b"])

    def test_long_text(self):
        text = "word, " * 1000 + "Priya " + "word. " * 1000 + "Priya"
        expected = [i for i in range(len(text)) if text.startswith("Priya", i)]
        self.assertEqual([e["start"] for e in self._analyze(text).json], expected)

    def test_chunks_cover_the_text(self):
        for size in (1, 124, 125, 149, 150, 151, 275, 276, 999):
            words = [f"w{i}" for i in range(size)]
            text = " ".join(words)
            chunks = server.split_chunks(text)
            seen = {word for _offset, chunk in chunks for word in chunk.split()}
            self.assertEqual(seen, set(words))
            for offset, chunk in chunks:
                self.assertEqual(text[offset : offset + len(chunk)], chunk)
                self.assertLessEqual(len(chunk.split()), server.CHUNK_WORDS)

    def test_invalid(self):
        for text, kwargs, status in (
            (None, {}, 400),
            ([1], {}, 400),
            ("x", {"score_threshold": 2}, 400),
            (["x"] * 65, {}, 413),
        ):
            self.assertEqual(self._analyze(text, **kwargs).status_code, status)
        self.assertEqual(self.client.post("/analyze", json=[]).status_code, 400)


if __name__ == "__main__":
    unittest.main()
