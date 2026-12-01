# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAiPrivacyEngine(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param(
            "ai_privacy_guard.models_without_policy", "scrub"
        )
        cls.Policy = cls.env["ai.privacy.policy"]
        cls.Rule = cls.env["ai.privacy.rule"]
        cls.Engine = cls.env["ai.privacy.engine"]
        cls.Session = cls.env["ai.privacy.session"]
        cls.Audit = cls.env["ai.privacy.audit"]

        # Archive shipped preset policies to test controlled rules deterministically.
        cls.Policy.search([]).write({"active": False})

        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        cls.f_name = cls.env["ir.model.fields"]._get("res.partner", "name")
        cls.f_vat = cls.env["ir.model.fields"]._get("res.partner", "vat")
        cls.f_email = cls.env["ir.model.fields"]._get("res.partner", "email")
        cls.f_lat = cls.env["ir.model.fields"]._get("res.partner", "partner_latitude")
        cls.f_create_date = cls.env["ir.model.fields"]._get(
            "res.partner", "create_date"
        )

        cls.policy = cls.Policy.create(
            {
                "name": "Test Partner Policy",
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
                    Command.create({"field_id": cls.f_lat.id, "action": "scale"}),
                ],
            }
        )

        cls.company_partner = cls.env["res.partner"].create(
            {
                "name": "Acme Secreta SL",
                "is_company": True,
                "vat": "ESB12345678",
                "email": "secret@acme.test",
                "partner_latitude": 10.0,
                "comment": "<p>Notes on Acme Secreta SL and literal [PARTNER_01]</p>",
            }
        )
        cls.child_partner = cls.env["res.partner"].create(
            {
                "name": "Juana Pérez",
                "parent_id": cls.company_partner.id,
                "vat": "12345678Z",
                "email": "juana@acme.test",
                "partner_latitude": 25.0,
            }
        )
        cls.internal_user = cls.env["res.users"].create(
            {
                "name": "Carlos Usuario",
                "login": "carlos_privacy_test",
                "email": "carlos@acme.test",
                "group_ids": [Command.set([cls.env.ref("base.group_user").id])],
            }
        )
        cls.other_user = cls.env["res.users"].create(
            {
                "name": "Otro Usuario",
                "login": "other_privacy_test",
                "email": "other@acme.test",
                "group_ids": [Command.set([cls.env.ref("base.group_user").id])],
            }
        )

    def test_block_removes_key(self):
        res = self.Engine.sanitize_records(
            self.company_partner,
            field_names=["name", "vat", "email"],
        )
        row = res["records"][0]
        self.assertNotIn("email", row)
        self.assertEqual(res["masked"]["email"], "block")

    def test_redact_replaces_with_redacted(self):
        res = self.Engine.sanitize_records(
            self.company_partner,
            field_names=["name", "vat"],
        )
        self.assertEqual(res["records"][0]["vat"], "[REDACTED]")

    def test_pseudonymize_deterministic_and_session_reuse(self):
        res1 = self.Engine.sanitize_records(
            self.company_partner | self.child_partner,
            field_names=["name"],
        )
        tok1 = res1["records"][0]["name"]
        tok2 = res1["records"][1]["name"]
        self.assertEqual(tok1, "[PARTNER_01]")
        self.assertEqual(tok2, "[PARTNER_02]")
        self.assertNotEqual(tok1, tok2)

        # Reusing the same session_key yields the exact same tokens.
        res2 = self.Engine.sanitize_records(
            self.company_partner,
            field_names=["name"],
            session_key=res1["session_key"],
        )
        self.assertEqual(res2["records"][0]["name"], "[PARTNER_01]")

    def test_no_leak_across_direct_m2o_x2m_and_related_user(self):
        res_partners = self.Engine.sanitize_records(
            self.company_partner | self.child_partner,
            field_names=[
                "name",
                "vat",
                "email",
                "parent_id",
                "child_ids",
                "comment",
            ],
        )
        res_user = self.Engine.sanitize_records(
            self.internal_user,
            field_names=["name", "email", "partner_id", "login"],
            session_key=res_partners["session_key"],
        )
        blob = json.dumps(
            [res_partners["records"], res_user["records"]], ensure_ascii=False
        )
        for secret in (
            "Acme Secreta SL",
            "ESB12345678",
            "secret@acme.test",
            "Juana Pérez",
            "12345678Z",
            "juana@acme.test",
            "Carlos Usuario",
            "carlos@acme.test",
        ):
            self.assertNotIn(secret, blob)

    def test_relational_m2o_and_x2m_display_name_pseudonymized(self):
        res = self.Engine.sanitize_records(
            self.company_partner | self.child_partner,
            field_names=["name", "parent_id", "child_ids"],
        )
        company_row, child_row = res["records"]
        self.assertEqual(child_row["name"], "[PARTNER_02]")
        self.assertEqual(child_row["parent_id"]["display_name"], "[PARTNER_01]")
        self.assertEqual(
            company_row["child_ids"][0]["display_name"],
            "[PARTNER_02_B]",
        )

    def test_scale_preserves_ratio(self):
        other = self.env["res.partner"].create(
            {"name": "Beta SL", "partner_latitude": 25.0}
        )
        res = self.Engine.sanitize_records(
            self.company_partner | other,
            field_names=["partner_latitude"],
        )
        v1 = res["records"][0]["partner_latitude"]
        v2 = res["records"][1]["partner_latitude"]
        self.assertNotEqual(v1, 10.0)
        self.assertNotEqual(v2, 25.0)
        self.assertAlmostEqual(v2 / v1, 2.5, places=1)

    def test_generalize_numeric_and_datetime(self):
        other = self.env["res.partner"].create(
            {"name": "Beta SL", "partner_latitude": 25.0}
        )
        lat_rule = self.policy.rule_ids.filtered(lambda r: r.field_id == self.f_lat)
        lat_rule.write({"action": "generalize", "bucket_size": 10.0})
        date_rule = self.Rule.create(
            {
                "policy_id": self.policy.id,
                "field_id": self.f_create_date.id,
                "action": "generalize",
            }
        )
        try:
            res = self.Engine.sanitize_records(
                self.company_partner | other,
                field_names=["partner_latitude", "create_date"],
            )
            self.assertEqual(res["records"][0]["partner_latitude"], "10-20")
            self.assertEqual(res["records"][1]["partner_latitude"], "20-30")
            self.assertRegex(res["records"][0]["create_date"], r"^\d{4}-\d{2}$")
        finally:
            lat_rule.write({"action": "scale", "bucket_size": 1000.0})
            date_rule.unlink()

    def test_allowlist_mode_blocks_unlisted_fields(self):
        self.policy.mode = "allowlist"
        try:
            res = self.Engine.sanitize_records(
                self.company_partner,
                field_names=["name", "vat", "city", "website"],
            )
            row = res["records"][0]
            self.assertIn("name", row)
            self.assertIn("vat", row)
            self.assertNotIn("city", row)
            self.assertNotIn("website", row)
        finally:
            self.policy.mode = "denylist"

    def test_free_text_scrubs_secrets_and_neutralizes_injected_tokens(self):
        res = self.Engine.sanitize_records(
            self.company_partner,
            field_names=["name", "comment"],
        )
        comment_out = res["records"][0]["comment"]
        self.assertNotIn("Acme Secreta SL", comment_out)
        self.assertIn("[PARTNER_01]", comment_out)
        self.assertIn("(PARTNER_01)", comment_out)

        restored = self.Engine.restore_response(comment_out, res["session_key"])
        self.assertIn("Acme Secreta SL", restored)
        self.assertIn("(PARTNER_01)", restored)

    def test_restore_response_roundtrip_and_tolerant_variants(self):
        res = self.Engine.sanitize_records(
            self.company_partner,
            field_names=["name"],
        )
        llm_reply = "Client [PARTNER_01], [partner_1], and [PARTNER-01] confirmed."
        restored = self.Engine.restore_response(llm_reply, res["session_key"])
        self.assertEqual(
            restored,
            "Client Acme Secreta SL, Acme Secreta SL, and Acme Secreta SL confirmed.",
        )

    def test_restore_respects_record_access_rule(self):
        engine_as_user = self.Engine.with_user(self.internal_user)
        res = engine_as_user.sanitize_records(
            self.company_partner,
            field_names=["name"],
        )
        # Revoke read access for internal users on company_partner.
        self.env["ir.rule"].create(
            {
                "name": "Block test partner for internal users",
                "model_id": self.partner_model.id,
                "groups": [Command.link(self.env.ref("base.group_user").id)],
                "domain_force": f"[('id', '!=', {self.company_partner.id})]",
            }
        )
        self.env.invalidate_all()

        restored = engine_as_user.restore_response(
            "Partner [PARTNER_01] status",
            res["session_key"],
        )
        self.assertEqual(restored, "Partner [PARTNER_01] status")

    def test_session_access_denied_for_other_user(self):
        res = self.Engine.with_user(self.internal_user).sanitize_records(
            self.company_partner,
            field_names=["name"],
        )
        with self.assertRaises(AccessError):
            self.Engine.with_user(self.other_user).restore_response(
                "Hello [PARTNER_01]",
                res["session_key"],
            )

    def test_session_payload_stored_encrypted(self):
        res = self.Engine.sanitize_records(
            self.company_partner,
            field_names=["name"],
        )
        session = self.Session.sudo().search(
            [("key_digest", "=", self.Session._hash_key(res["session_key"]))],
            limit=1,
        )
        self.assertTrue(session)
        self.assertNotIn("Acme Secreta SL", session.payload)
        self.assertNotIn("PARTNER_01", session.payload)

    def test_audit_log_metadata_only(self):
        res = self.Engine.sanitize_records(
            self.company_partner,
            field_names=["name", "vat", "email"],
            context_source="mcp",
        )
        self.Engine.restore_response(
            "Check [PARTNER_01]",
            res["session_key"],
            context_source="mcp",
        )
        logs = self.Audit.sudo().search([], limit=2)
        self.assertEqual(len(logs), 2)
        restore_log, sanitize_log = logs[0], logs[1]
        self.assertEqual(sanitize_log.operation, "sanitize")
        self.assertEqual(sanitize_log.context_source, "mcp")
        self.assertEqual(
            sanitize_log.fields_masked,
            {"name": "pseudonymize", "vat": "redact", "email": "block"},
        )
        self.assertEqual(len(sanitize_log.session_ref), 8)
        self.assertNotEqual(sanitize_log.session_ref, res["session_key"])
        self.assertEqual(restore_log.operation, "restore")
        self.assertEqual(restore_log.action_count, 1)

        audit_blob = json.dumps(
            logs.read(["model_name", "fields_masked", "session_ref"]),
            ensure_ascii=False,
        )
        self.assertNotIn("Acme Secreta SL", audit_blob)
        self.assertNotIn("ESB12345678", audit_blob)

    def test_multi_company_policy_isolation(self):
        company_2 = self.env["res.company"].create({"name": "Second Company"})
        self.Policy.create(
            {
                "name": "Company 2 Redact Name",
                "model_id": self.partner_model.id,
                "company_id": company_2.id,
                "rule_ids": [
                    Command.create({"field_id": self.f_name.id, "action": "redact"})
                ],
            }
        )
        res_c1 = self.Engine.sanitize_records(
            self.company_partner,
            field_names=["name"],
        )
        self.assertEqual(res_c1["records"][0]["name"], "[PARTNER_01]")

        res_c2 = self.Engine.with_company(company_2).sanitize_records(
            self.company_partner,
            field_names=["name"],
        )
        self.assertEqual(res_c2["records"][0]["name"], "[REDACTED]")

    def test_sanitize_unreadable_record_raises_access_error(self):
        self.env["ir.rule"].create(
            {
                "name": "Deny read on test partner",
                "model_id": self.partner_model.id,
                "groups": [Command.link(self.env.ref("base.group_user").id)],
                "domain_force": f"[('id', '!=', {self.company_partner.id})]",
            }
        )
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            self.Engine.with_user(self.internal_user).sanitize_records(
                self.company_partner,
                field_names=["name"],
            )

    def test_sanitize_text_helper(self):
        res = self.Engine.sanitize_records(
            self.company_partner,
            field_names=["name"],
        )
        scrubbed = self.Engine.sanitize_text(
            "Talk to Acme Secreta SL about [PARTNER_01]",
            res["session_key"],
        )
        self.assertEqual(scrubbed, "Talk to [PARTNER_01] about (PARTNER_01)")

    def test_sanitize_rpc_entrypoint(self):
        res = self.Engine.sanitize(
            "res.partner",
            [self.company_partner.id],
            field_names=["name", "vat", "email"],
            context_source="oca_ai",
        )
        self.assertEqual(res["model"], "res.partner")
        self.assertEqual(res["records"][0]["name"], "[PARTNER_01]")
        self.assertEqual(res["records"][0]["vat"], "[REDACTED]")
        self.assertNotIn("email", res["records"][0])
