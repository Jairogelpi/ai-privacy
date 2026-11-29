# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json
import random

from odoo.tests import BaseCase, tagged

from ..tools.entities import detect_identifiers, detect_names
from ..tools.folding import fold_key
from ..tools.text_scrubber import TextScrubber, TextSettings
from ..tools.token_vault import TOKEN_LIKE_RE, TokenVault

ROUNDS = 1500
WORDS = (
    "Juan Pérez Ana Zubizarreta O'Neil [ACME] (B) Müller İlker ßtraße Ltd. Li-Wei "
    "A1 12345678Z x@y.es [PARTNER_01] ﬁona Ελένη 李小龙 "
    "😀 de la ​Z C++ $1 \1 ."
).split()
NOISE = (
    "hola , [ ] _ 01 \\ PARTNER_01 [PARTNER_01_B] [PARTNER\\_01] é \u0301 \u200d paco"
).split() + [" ", "  ", "\n", "\N{NO-BREAK SPACE}"]


def _detect(text):
    yield from detect_identifiers(text)
    yield from detect_names(text)


@tagged("post_install", "-at_install")
class TestAiPrivacyFuzz(BaseCase):
    """Invariants that must hold whatever the names and the text are."""

    def test_invariants(self):
        for seed in range(ROUNDS):
            with self.subTest(seed=seed):
                self._check_round(random.Random(seed))

    def _check_round(self, rng):
        vault = TokenVault()
        names = [
            " ".join(rng.choices(WORDS, k=rng.randint(1, 3)))
            for _i in range(rng.randint(1, 5))
        ]
        for name in names:
            identity = f"partner,{rng.randint(1, 4)}"
            vault.issue("PARTNER", name, identity=identity, is_name=True)
        pieces = [*names, *WORDS, *NOISE]
        text = "".join(
            rng.choice(pieces) + rng.choice(("", " "))
            for _i in range(rng.randint(1, 12))
        )
        scrubber = TextScrubber(vault, "[REDACTED]", _detect)
        outbound = scrubber.scrub(text, TextSettings(extended=True))
        vault = TokenVault(json.loads(json.dumps(vault.to_dict())))

        # No known name is sent.
        visible = fold_key(TOKEN_LIKE_RE.sub("\0", outbound))
        for name in map(fold_key, names):
            if len(name) > 5:
                self.assertNotIn(name, visible)
        # Nobody can forge a token.
        for match in TOKEN_LIKE_RE.finditer(outbound):
            self.assertIn(f"{match[1]}_{match[2]}", vault.token_ids)
        # Every token can be restored.
        restored, tokens = vault.restore(outbound, lambda sources: True)
        self.assertEqual(len(tokens), len(TOKEN_LIKE_RE.findall(outbound)))
        self.assertIsInstance(restored, str)
