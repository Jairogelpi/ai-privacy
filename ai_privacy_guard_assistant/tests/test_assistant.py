# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from unittest.mock import Mock, patch

import requests

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

POST = "odoo.addons.ai_privacy_guard_assistant.tools.llm_client.requests.post"


def _reply(content, status_code=200):
    answer = {"choices": [{"message": {"content": content}}]}
    return Mock(status_code=status_code, json=lambda: answer)


@tagged("post_install", "-at_install")
class TestAssistant(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.params = cls.env["ir.config_parameter"].sudo()
        for name, value in (
            ("url", "http://llm.test/v1/"),
            ("model", "some-model"),
            ("api_key", "k3y"),
        ):
            cls.params.set_param(f"ai_privacy_guard_assistant.{name}", value)
        cls.params.set_param("ai_privacy_guard_ner.url", "")
        cls.env["ai.privacy.policy"].search([]).active = False
        get_field = cls.env["ir.model.fields"]._get
        cls.env["ai.privacy.policy"].create(
            {
                "name": "Contacts",
                "model_id": cls.env["ir.model"]._get_id("res.partner"),
                "rule_ids": [
                    Command.create(
                        {
                            "field_id": get_field("res.partner", name).id,
                            "action": action,
                        }
                    )
                    for name, action in (("name", "pseudonymize"), ("vat", "redact"))
                ],
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Zubizarreta SL",
                "vat": "SECRET-VAT",
                "comment": "Zubizarreta SL owes us. Mail a.b@mail.test",
            }
        )
        cls.user = new_test_user(cls.env, "aipg_ask", groups="base.group_user")

    def _wizard(self, user=None, question="Is Zubizarreta SL a good payer?"):
        return (
            self.env["ai.privacy.ask"]
            .with_user(user or self.user)
            .with_context(active_model="res.partner", active_id=self.partner.id)
            .create({"question": question})
        )

    def test_answer_is_decoded(self):
        wizard = self._wizard()
        self.assertEqual(wizard.record_ref, self.partner)
        reply = _reply(r"**[NAME\_01]** owes us: write to [EMAIL_01]. [NAME_99]")
        with patch(POST, return_value=reply) as post:
            action = wizard.action_ask()
        self.assertEqual(
            wizard.answer,
            "**Zubizarreta SL** owes us: write to a.b@mail.test. [NAME_99]",
        )
        self.assertEqual(action["res_id"], wizard.id)
        self.assertFalse(wizard.error)
        # The provider has seen nothing.
        payload = str(post.call_args)
        for value in ("Zubizarreta", "SECRET-VAT", "a.b@mail"):
            self.assertNotIn(value, payload)
            self.assertNotIn(value, wizard.sent)
        self.assertIn("Is [NAME_01] a good payer?", payload)
        self.assertEqual(post.call_args.args, ("http://llm.test/v1/chat/completions",))
        self.assertEqual(
            post.call_args.kwargs["headers"], {"Authorization": "Bearer k3y"}
        )
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_audit(self):
        with patch(POST, return_value=_reply("[NAME_01]")):
            self._wizard().action_ask()
        logs = self.env["ai.privacy.audit"].search(
            [("context_source", "=", "assistant"), ("user_id", "=", self.user.id)]
        )
        self.assertEqual(
            sorted(logs.mapped("operation")), ["restore", "sanitize", "sanitize"]
        )

    def test_failures_keep_the_audit(self):
        for failure in (
            requests.ConnectionError("k3y"),
            _reply("x", 500),
            _reply("x", 302),
            _reply(None),
            _reply("  "),
            Mock(status_code=200, json=Mock(side_effect=ValueError)),
            Mock(status_code=200, json=lambda: {"choices": []}),
            Mock(status_code=200, json=lambda: None),
        ):
            wizard = self._wizard()
            domain = [("context_source", "=", "assistant")]
            before = self.env["ai.privacy.audit"].search_count(domain)
            with self.subTest(failure=failure), patch(POST, side_effect=[failure]):
                wizard.action_ask()
                self.assertTrue(wizard.error)
                self.assertNotIn("k3y", wizard.error)
                self.assertFalse(wizard.answer)
                self.assertEqual(
                    self.env["ai.privacy.audit"].search_count(domain), before + 2
                )

    def test_asking_again_clears_the_previous_answer(self):
        wizard = self._wizard()
        with patch(POST, side_effect=[_reply("[NAME_01]"), _reply("x", 500)]):
            wizard.action_ask()
            self.assertEqual(wizard.answer, "Zubizarreta SL")
            wizard.action_ask()
        self.assertFalse(wizard.answer)
        self.assertFalse(wizard.received)

    def test_not_configured(self):
        self.params.set_param("ai_privacy_guard_assistant.url", "")
        with patch(POST) as post, self.assertRaises(UserError):
            self._wizard().action_ask()
        post.assert_not_called()

    def test_unreadable_record(self):
        company = self.env["res.company"].create({"name": "Other"})
        wizard = self._wizard()
        self.partner.company_id = company
        with patch(POST) as post, self.assertRaises(AccessError):
            wizard.action_ask()
        post.assert_not_called()

    def test_answers_are_private(self):
        wizard = self._wizard()
        other = new_test_user(self.env, "aipg_other", groups="base.group_user")
        with self.assertRaises(AccessError):
            wizard.with_user(other).read(["answer"])
        portal = new_test_user(self.env, "aipg_portal", groups="base.group_portal")
        with self.assertRaises(AccessError):
            self._wizard(portal)

    def test_only_models_with_policy(self):
        models = dict(self.env["ai.privacy.ask"]._selection_record_ref())
        self.assertEqual(list(models), ["res.partner"])
        wizard = self.env["ai.privacy.ask"].with_context(
            active_model="res.country", active_id=self.env.ref("base.es").id
        )
        self.assertNotIn("record_ref", wizard.default_get(["record_ref"]))

    def test_settings(self):
        Settings = self.env["res.config.settings"]
        for values in (
            {"ai_privacy_assistant_url": "ftp://x"},
            {"ai_privacy_assistant_timeout": 0},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                Settings.create(values)
