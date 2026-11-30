# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from unittest.mock import Mock, patch

import requests

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from ..tools.generic_people import trim_generic

POST = "requests.Session.post"
LOGGER = "odoo.addons.ai_privacy_guard_ner.models.ai_privacy_engine"
NAMES = {"aitziber": "PERSON", "zorgle": "health condition"}


def _answer(texts):
    return [
        [
            {
                "entity_type": kind,
                "start": text.index(name),
                "end": text.index(name) + len(name),
                "score": 0.9,
            }
            for name, kind in NAMES.items()
            if name in text
        ]
        for text in texts
    ]


def _post(url, json, **kwargs):
    return Mock(status_code=200, json=lambda: _answer(json["text"]))


def _reply(answer, status_code=200):
    return Mock(status_code=status_code, json=lambda: answer)


@tagged("post_install", "-at_install")
class TestNer(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.params = cls.env["ir.config_parameter"].sudo()
        cls.params.set_param("ai_privacy_guard_ner.url", "http://ner.test/")
        cls.params.set_param("ai_privacy_guard_ner.failure", "block")
        cls.Engine = cls.env["ai.privacy.engine"]
        cls.env["ai.privacy.policy"].search([]).active = False
        cls.policy = cls.env["ai.privacy.policy"].create(
            {
                "name": "Contacts",
                "model_id": cls.env["ir.model"]._get_id("res.partner"),
                "rule_ids": [
                    Command.create(
                        {
                            "field_id": cls.env["ir.model.fields"]
                            ._get("res.partner", "name")
                            .id,
                            "action": "pseudonymize",
                        }
                    )
                ],
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {"name": "Acme", "comment": "ask aitziber, a.b@mail.test", "ref": "R1"}
        )

    def _sanitize(self, records=None, names=("comment",)):
        return self.Engine.sanitize_records(records or self.partner, list(names))

    def test_detection(self):
        with patch(POST, side_effect=_post) as post:
            result = self._sanitize(names=("comment", "ref"))
        row = result["records"][0]
        self.assertEqual(row["comment"], "ask [PERSON_01], [EMAIL_01]")
        self.assertEqual(
            self.Engine.restore_response(row["comment"], result["session_key"]),
            "ask aitziber, a.b@mail.test",
        )
        # Single words are not analyzed, and the text goes nowhere else.
        self.assertEqual(
            post.call_args.kwargs["json"]["text"], ["ask aitziber, a.b@mail.test"]
        )
        self.assertEqual(post.call_args.args, ("http://ner.test/analyze",))
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_proxies_are_ignored(self):
        sessions = []

        def post(session, url, **kwargs):
            sessions.append(session)
            return _post(url, **kwargs)

        with patch(POST, autospec=True, side_effect=post):
            self._sanitize()
        self.assertFalse(sessions[0].trust_env)

    def test_invalid_kind(self):
        self.partner.comment = "has a zorgle"
        with patch(POST, side_effect=_post):
            row = self._sanitize()["records"][0]
        self.assertEqual(row["comment"], "has a [ENTITY_01]")

    def test_generic_people(self):
        for text, expected in (
            ("el cliente", ""),
            ("Who is the director", ""),
            ("La Señora", ""),
            ("...", ""),
            ("Rosa", "Rosa"),
            ("el cliente rosa", "rosa"),
            ("Baja de Yassine", "Yassine"),
            ("rosa la modista", "rosa"),
            ("director Sun", "Sun"),
            ("Le Thi", "Le Thi"),
            ("nina aranda", "nina aranda"),
            # Some generic words are surnames too.
            ("Ana Primo", "Ana Primo"),
        ):
            with self.subTest(text=text):
                start, end = trim_generic(text, 0, len(text))
                self.assertEqual(text[start:end], expected)

    def test_generic_people_are_kept(self):
        self.partner.comment = "ask the customer, aitziber"
        names = {"the customer": "PERSON", "aitziber": "PERSON"}
        with patch.dict(NAMES, names), patch(POST, side_effect=_post):
            row = self._sanitize()["records"][0]
        self.assertEqual(row["comment"], "ask the customer, [PERSON_01]")

    def test_only_people_can_be_generic(self):
        self.partner.comment = "the password is customer"
        with (
            patch.dict(NAMES, {"customer": "PASSWORD"}),
            patch(POST, side_effect=_post),
        ):
            row = self._sanitize()["records"][0]
        self.assertEqual(row["comment"], "the password is [PASSWORD_01]")

    def test_known_values_win(self):
        other = self.env["res.partner"].create({"name": "aitziber"})
        self.partner.parent_id = other
        with patch(POST, side_effect=_post):
            row = self._sanitize()["records"][0]
        self.assertRegex(row["comment"], r"^ask \[NAME_\d+\]")

    def test_text_helper(self):
        with patch(POST, side_effect=_post):
            key = self._sanitize(names=("name",))["session_key"]
            self.assertEqual(
                self.Engine.sanitize_text("tell aitziber now", key),
                "tell [PERSON_01] now",
            )

    def test_batches(self):
        partners = self.env["res.partner"].create(
            [{"name": f"P{i}", "comment": f"aitziber {i}"} for i in range(40)]
            + [{"name": "Last", "comment": "aitziber 1"}]
        )
        with patch(POST, side_effect=_post) as post:
            rows = self._sanitize(partners)["records"]
        sizes = [len(call.kwargs["json"]["text"]) for call in post.call_args_list]
        self.assertEqual(sizes, [32, 8])
        self.assertTrue(all("aitziber" not in row["comment"] for row in rows))

    def test_long_texts_have_their_own_request(self):
        partners = self.env["res.partner"].create(
            [
                {"name": "A", "comment": "aitziber one"},
                {"name": "B", "comment": "aitziber " + "x y " * 2000},
                {"name": "C", "comment": "aitziber two"},
            ]
        )
        with patch(POST, side_effect=_post) as post:
            rows = self._sanitize(partners)["records"]
        self.assertEqual(post.call_count, 3)
        self.assertTrue(all("aitziber" not in row["comment"] for row in rows))

    def test_opt_out(self):
        self.policy.extended_detection = False
        with patch(POST) as post:
            self._sanitize()
        post.assert_not_called()

    def test_not_configured(self):
        self.params.set_param("ai_privacy_guard_ner.url", "")
        with patch(POST) as post:
            row = self._sanitize()["records"][0]
        post.assert_not_called()
        self.assertEqual(row["comment"], "ask aitziber, [EMAIL_01]")

    def test_failures_send_nothing(self):
        entity = {"entity_type": "PERSON", "start": 0, "end": 3}
        failures = [
            requests.ConnectionError("secret"),
            requests.Timeout(),
            _reply([[]], 500),
            _reply([[]], 302),
            Mock(status_code=200, json=Mock(side_effect=ValueError)),
            *map(
                _reply,
                (
                    None,
                    {},
                    [],
                    [[], []],
                    [None],
                    [[None]],
                    [[{}]],
                    [[{**entity, "end": 1000}]],
                    [[{**entity, "start": -1}]],
                    [[{**entity, "start": 3}]],
                    [[{**entity, "start": "0"}]],
                    [[{**entity, "entity_type": None}]],
                ),
            ),
        ]
        for failure in failures:
            with (
                self.subTest(failure=failure),
                patch(POST, side_effect=[failure]),
                self.assertRaises(UserError) as error,
            ):
                self._sanitize()
            self.assertNotIn("secret", str(error.exception))

    def test_fall_back_to_rules(self):
        self.params.set_param("ai_privacy_guard_ner.failure", "rules")
        with (
            patch(POST, side_effect=requests.ConnectionError()),
            mute_logger(LOGGER),
        ):
            row = self._sanitize()["records"][0]
        self.assertEqual(row["comment"], "ask aitziber, [EMAIL_01]")

    def test_settings(self):
        Settings = self.env["res.config.settings"]
        Settings.create({"ai_privacy_ner_url": "https://ner.test"})
        for values in (
            {"ai_privacy_ner_url": "file:///etc/passwd"},
            {"ai_privacy_ner_url": "http://"},
            {"ai_privacy_ner_min_score": 0},
            {"ai_privacy_ner_min_score": 1.5},
            {"ai_privacy_ner_timeout": 0},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                Settings.create(values)
