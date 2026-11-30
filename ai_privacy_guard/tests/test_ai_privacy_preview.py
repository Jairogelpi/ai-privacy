# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAiPrivacyPreview(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param(
            "ai_privacy_guard.models_without_policy", "scrub"
        )
        cls.Policy = cls.env["ai.privacy.policy"]
        cls.Engine = cls.env["ai.privacy.engine"]
        cls.Audit = cls.env["ai.privacy.audit"]

        cls.Policy.search([]).write({"active": False})

        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        cls.f_name = cls.env["ir.model.fields"]._get("res.partner", "name")
        cls.f_vat = cls.env["ir.model.fields"]._get("res.partner", "vat")
        cls.f_email = cls.env["ir.model.fields"]._get("res.partner", "email")

        cls.policy = cls.Policy.create(
            {
                "name": "Preview Test Policy",
                "model_id": cls.partner_model.id,
                "mode": "denylist",
                "apply_on_free_text": True,
                "rule_ids": [
                    Command.create(
                        {
                            "field_id": cls.f_name.id,
                            "action": "pseudonymize",
                            "token_prefix": "PARTNER",
                        }
                    ),
                    Command.create({"field_id": cls.f_vat.id, "action": "redact"}),
                    Command.create({"field_id": cls.f_email.id, "action": "block"}),
                ],
            }
        )

        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Acme Secreta SL",
                "vat": "ESB12345678",
                "email": "ceo@acme-secreta.test",
                "comment": "<p>Review Acme Secreta SL renewal terms.</p>",
            }
        )

        cls.internal_user = cls.env["res.users"].create(
            {
                "name": "Preview Non-Manager",
                "login": "preview_non_manager",
                "email": "nonmanager@acme.test",
                "group_ids": [Command.set([cls.env.ref("base.group_user").id])],
            }
        )

    def test_preview_data_fields_actions_and_sorting(self):
        data = self.Engine.get_preview_data("res.partner", self.partner.id)
        self.assertEqual(data["model"], "res.partner")
        self.assertEqual(data["record_name"], "Acme Secreta SL")

        by_name = {item["name"]: item for item in data["fields"]}
        self.assertEqual(by_name["name"]["action"], "pseudonymize")
        self.assertEqual(by_name["name"]["sanitized"], "[PARTNER_01]")
        self.assertTrue(by_name["name"]["present"])

        self.assertEqual(by_name["vat"]["action"], "redact")
        self.assertEqual(by_name["vat"]["sanitized"], "[REDACTED]")

        self.assertEqual(by_name["email"]["action"], "block")
        self.assertFalse(by_name["email"]["present"])
        self.assertFalse(by_name["email"]["sanitized"])

        self.assertEqual(by_name["comment"]["action"], "free_text")
        self.assertIn("[PARTNER_01]", by_name["comment"]["sanitized"])

        payload_json = json.dumps(data["payload"], ensure_ascii=False)
        self.assertNotIn("Acme Secreta SL", payload_json)
        self.assertNotIn("ESB12345678", payload_json)
        self.assertNotIn("ceo@acme-secreta.test", payload_json)

        # Affected fields must be sorted before unaffected fields.
        seen_unaffected = False
        for item in data["fields"]:
            if not item["action"]:
                seen_unaffected = True
            elif seen_unaffected:
                self.fail("Affected field appeared after an unaffected field.")

    def test_preview_requires_manager_group(self):
        engine_user = self.Engine.with_user(self.internal_user)
        with self.assertRaises(AccessError):
            engine_user.get_preview_models()
        with self.assertRaises(AccessError):
            engine_user.get_preview_data("res.partner", self.partner.id)

    def test_get_preview_models_includes_res_partner(self):
        models_list = self.Engine.get_preview_models()
        self.assertIn("res.partner", {item["model"] for item in models_list})

    def test_preview_labels_are_translated(self):
        self.env["res.lang"]._activate_lang("es_ES")
        self.f_email.with_context(lang="es_ES").field_description = "Correo"
        data = self.Engine.with_context(lang="es_ES").get_preview_data(
            "res.partner", self.partner.id
        )
        labels = {field["name"]: field["label"] for field in data["fields"]}
        self.assertEqual(labels["email"], "Correo")

    def test_preview_blank_is_empty(self):
        for value in (" ", "\n\n  \n", "\N{NO-BREAK SPACE}"):
            self.assertEqual(self.Engine._format_preview_value(value), "")

    def test_policy_action_open_preview(self):
        action = self.policy.action_open_preview()
        self.assertEqual(action["type"], "ir.actions.client")
        self.assertEqual(action["tag"], "ai_privacy_guard.privacy_preview")
        self.assertEqual(action["context"]["default_model"], "res.partner")

    def test_preview_writes_manual_preview_audit(self):
        self.Engine.get_preview_data("res.partner", self.partner.id)
        log = self.Audit.sudo().search(
            [("context_source", "=", "manual_preview")],
            limit=1,
        )
        self.assertTrue(log)
        self.assertEqual(log.operation, "sanitize")
        self.assertEqual(log.model_name, "res.partner")
