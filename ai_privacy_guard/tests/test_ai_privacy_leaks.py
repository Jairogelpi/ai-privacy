# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.service.model import call_kw
from odoo.tests import TransactionCase, tagged

from ..tools.sanitize_run import SanitizeRun
from ..tools.text_scrubber import TextScrubber, TextSettings, ValueIndex
from ..tools.token_vault import TokenVault
from ..tools.values import bucket_label


@tagged("post_install", "-at_install")
class TestAiPrivacyLeaks(TransactionCase):
    """Each test reproduces a way in which protected data could get out."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_str(
            "ai_privacy_guard.models_without_policy", "scrub"
        )
        cls.Engine = cls.env["ai.privacy.engine"]
        cls.Policy = cls.env["ai.privacy.policy"]
        cls.Policy.search([]).active = False
        cls.policy = cls._create_policy(
            "res.partner",
            {"name": "pseudonymize", "email": "redact", "street": "block"},
        )
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Acme Secreta SL",
                "email": "ceo@acme-secreta.test",
                "street": "Calle Falsa 123",
                "comment": "<p>Acme Secreta SL, Calle Falsa 123</p>",
            }
        )

    @classmethod
    def _create_policy(cls, model, actions, **values):
        get_field = cls.env["ir.model.fields"]._get
        return cls.Policy.create(
            {
                "name": model,
                "model_id": cls.env["ir.model"]._get_id(model),
                "rule_ids": [
                    Command.create(
                        {"field_id": get_field(model, name).id, "action": action}
                    )
                    for name, action in actions.items()
                ],
                **values,
            }
        )

    def _sanitize(self, record, *names, **kwargs):
        return self.Engine.sanitize_records(record, list(names) or None, **kwargs)

    def assertNoLeak(self, result):
        blob = json.dumps(result["records"], ensure_ascii=False).casefold()
        for secret in ("acme secreta", "ceo@acme-secreta.test", "calle falsa"):
            self.assertNotIn(secret, blob)

    def test_single_field_requests(self):
        for scan in (True, False):
            self.policy.apply_on_free_text = scan
            for name in (
                "display_name",
                "complete_name",
                "email_formatted",
                "contact_address",
            ):
                with self.subTest(field=name, scan=scan):
                    self.assertNoLeak(self._sanitize(self.partner, name))

    def test_free_text_only_request(self):
        result = self._sanitize(self.partner, "comment")
        self.assertNoLeak(result)
        self.assertIn("[NAME_01]", result["records"][0]["comment"])

    def test_free_text_mentions_linked_record(self):
        child = self.env["res.partner"].create(
            {
                "name": "Juana",
                "parent_id": self.partner.id,
                "comment": "<p>Works at Acme Secreta SL</p>",
            }
        )
        self.assertNoLeak(self._sanitize(child, "comment"))

    def test_all_fields(self):
        self.assertNoLeak(self._sanitize(self.partner))

    def test_user_label(self):
        user = self.env["res.users"].create(
            {"name": "Acme Secreta", "login": "leak_test_login"}
        )
        self.assertNoLeak(self._sanitize(user, "display_name"))

    def test_related_allowlist(self):
        self.policy.mode = "allowlist"
        user = self.env["res.users"].create(
            {"name": "Someone", "login": "leak_test", "city": "Villasecreta"}
        )
        self.assertNotIn("city", self._sanitize(user, "city")["records"][0])

    def test_allowed_relation_keeps_label_policy(self):
        self._create_policy(
            "res.partner.bank", {"partner_id": "allow"}, mode="allowlist"
        )
        bank = self.env["res.partner.bank"].create(
            {
                "account_number": "ES9121000418450200051332",
                "partner_id": self.partner.id,
            }
        )
        result = self._sanitize(bank, "partner_id", "account_number")
        self.assertNoLeak(result)
        self.assertEqual(
            result["records"][0]["partner_id"],
            {"id": self.partner.id, "display_name": "[NAME_01]"},
        )

    def test_unreadable_related_record(self):
        child = self.env["res.partner"].create(
            {"name": "Juana", "parent_id": self.partner.id}
        )
        user = self.env["res.users"].create(
            {
                "name": "Reader",
                "login": "leak_test_reader",
                "group_ids": [Command.set(self.env.ref("base.group_user").ids)],
            }
        )
        self.env["ir.access"].create(
            {
                "name": "Hide the parent",
                "model_id": self.env["ir.model"]._get_id("res.partner"),
                "operation": "crud",
                "domain": f"[('id', '!=', {self.partner.id})]",
            }
        )
        self.env.invalidate_all()
        result = self.Engine.with_user(user).sanitize_records(
            child.with_user(user), ["parent_id"]
        )
        self.assertEqual(result["records"][0]["parent_id"], {"id": self.partner.id})

    def test_formatted_free_text(self):
        self.partner.comment = "<p>By <b>Acme</b> <em>Sec</em>reta SL</p>"
        result = self._sanitize(self.partner, "comment")
        self.assertEqual(result["records"][0]["comment"], "By [NAME_01]")

    def test_homonyms_get_different_tokens(self):
        homonyms = self.env["res.partner"].create([{"name": "Juan Gil"}] * 2)
        rows = self._sanitize(homonyms, "name")["records"]
        self.assertEqual([r["name"] for r in rows], ["[NAME_01]", "[NAME_02]"])

    def test_one_token_per_contact(self):
        child = self.env["res.partner"].create(
            {"name": "Juana", "parent_id": self.partner.id}
        )
        user = self.env["res.users"].create(
            {"login": "leak_test_identity", "partner_id": child.id}
        )
        first = self._sanitize(child, "name", "display_name")
        second = self._sanitize(
            user, "name", "partner_id", session_key=first["session_key"]
        )
        row = first["records"][0]
        self.assertEqual(row["name"], "[NAME_01]")
        self.assertEqual(row["display_name"], "[NAME_01_B]")
        self.assertEqual(second["records"][0]["name"], "[NAME_01]")
        self.assertEqual(
            second["records"][0]["partner_id"]["display_name"], "[NAME_01_B]"
        )
        # Each variant restores to its own text.
        self.assertEqual(
            self.Engine.restore_response(
                "[NAME_01] / [name 1 b]", first["session_key"]
            ),
            f"Juana / {child.display_name}",
        )

    def test_batch_scrubbing_only_searches_candidates(self):
        index = ValueIndex([f"persona num {i}" for i in range(2000)] + ["acme sl"])
        candidates = index.candidates("sold to persona num 1234 by acme")
        # The number and the shorter ones it starts with.
        self.assertEqual(
            [value.folded for value in candidates],
            ["persona num 1234", "persona num 123", "persona num 12", "persona num 1"],
        )

    def test_company_policy_follows_the_record(self):
        other = self.env["res.company"].create({"name": "Lax company"})
        self.env.user.company_ids = [Command.link(other.id)]
        self._create_policy("res.partner", {"city": "redact"}, company_id=other.id)
        self.partner.company_id = self.env.company
        engine = self.Engine.with_context(
            allowed_company_ids=[other.id, self.env.company.id]
        )
        self.assertNoLeak(
            engine.sanitize("res.partner", self.partner.ids, ["email", "name"])
        )

    def test_free_text_in_another_language(self):
        self.env["res.lang"]._activate_lang("es_ES")
        self._create_policy("res.partner.category", {"name": "redact"})
        tag = self.env["res.partner.category"].create({"name": "Very secret"})
        tag.with_context(lang="es_ES").name = "Muy reservado"
        self.partner.write(
            {
                "category_id": [Command.set(tag.ids)],
                "comment": "Muy reservado / Very secret",
            }
        )
        row = self._sanitize(self.partner, "category_id", "comment")["records"][0]
        self.assertEqual(row["comment"], "[REDACTED] / [REDACTED]")

    def test_credentials_are_never_sent(self):
        parameter = self.env["ir.config_parameter"].search([], limit=1)
        with self.assertRaises(AccessError):
            self._sanitize(parameter, "value")
        result = self._sanitize(self.env.user, "password")
        self.assertNotIn("password", result["records"][0])
        self.assertEqual(result["masked"], {"password": "block"})

    def test_binary_requires_explicit_allow(self):
        attachment = self.env["ir.attachment"].create(
            {"name": "doc", "raw": b"Acme Secreta SL"}
        )
        self.assertNotIn("raw", self._sanitize(attachment, "raw")["records"][0])
        self._create_policy("ir.attachment", {"raw": "allow"})
        row = self._sanitize(attachment, "raw")["records"][0]
        self.assertEqual(row["raw"], "Acme Secreta SL")

    def test_invalid_session_key(self):
        for key in (12, "unknown"):
            with self.subTest(key=key), self.assertRaises(UserError):
                self._sanitize(self.partner, "name", session_key=key)

    def test_model_without_policy_uses_session_values(self):
        session_key = self._sanitize(self.partner, "name")["session_key"]
        country = self.env["res.country"].create(
            {"name": "Land of Acme Secreta SL", "code": "X9"}
        )
        self.assertNoLeak(self._sanitize(country, "name", session_key=session_key))

    def test_redacted_values_remembered_by_session(self):
        session_key = self._sanitize(self.partner, "name")["session_key"]
        self.assertEqual(
            self.Engine.sanitize_text("Write to CEO@acme-secreta.test", session_key),
            "Write to [REDACTED]",
        )

    def test_injected_token_variants(self):
        self.partner.comment = "[name_1] [NAME-01] [ name 01 ] [NAME01]"
        result = self._sanitize(self.partner, "comment")
        comment = result["records"][0]["comment"]
        self.assertNotIn("[", comment)
        self.assertEqual(
            self.Engine.restore_response(comment, result["session_key"]), comment
        )

    def test_value_that_looks_like_a_token(self):
        self.partner.write({"name": "Acme [ES 01]", "comment": "By Acme [ES 01]"})
        result = self._sanitize(self.partner, "comment")
        self.assertEqual(result["records"][0]["comment"], "By [NAME_01]")

    def test_structured_text(self):
        run_result = {}
        run = SanitizeRun(self.env, TokenVault())
        self.Engine._put_structured(
            run_result,
            "data",
            {"owner": self.partner, "notes": ["Acme Secreta SL", 1, None]},
            run,
        )
        run.scrub({})
        self.assertEqual(
            run_result["data"],
            {
                "owner": {"id": self.partner.id, "display_name": "[NAME_01]"},
                "notes": ["[NAME_01]", 1, None],
            },
        )

    def test_session_secrets_at_rest(self):
        key = self._sanitize(self.partner, "name")["session_key"]
        sessions = self.env["ai.privacy.session"].sudo()
        session = sessions.search([], limit=1, order="id desc")
        self.assertNotIn(key, session.key_digest)
        with self.assertRaises(UserError):
            sessions._decrypt_data("another key", session.payload)

    def test_missing_database_secret(self):
        param_cls = type(self.env["ir.config_parameter"])
        orig_get_str = param_cls.get_str

        def fake_get_str(rec, key, default=""):
            if key == "database.secret":
                return ""
            return orig_get_str(rec, key, default)

        with (
            patch.object(param_cls, "get_str", fake_get_str),
            self.assertRaises(UserError),
        ):
            self._sanitize(self.partner, "name")

    def test_scale_factor_is_never_close_to_one(self):
        for _attempt in range(200):
            factor = TokenVault().scale_factor
            self.assertTrue(0.5 <= factor <= 0.8 or 1.25 <= factor <= 2.0)

    def test_bucket_labels(self):
        self.assertEqual(bucket_label(1234567890, 1000.0), "1234567000-1234568000")
        self.assertEqual(bucket_label(0.34, 0.1), "0.3-0.4")

    def test_scrubber(self):
        cases = [
            ("Ana", "banana, Ana", "banana, X"),
            ("ES9121000418450200051332", "ES91 2100 0418 4502 0005 1332", "X"),
            ("600 000 000", "+34600000000", "+34X"),
            ("+34 612 345 678", "tel 612345678", "tel X"),
            ("+34 612 345 678", "tel +34 612-345-678", "tel +X"),
            ("Acme Secreta SL", "acme\n secreta sl", "X"),
            ("12345678@mail.test", "to 12345678@mail.test", "to X"),
            ("İstanbul SA", "İSTANBUL SA istanbul sa", "X X"),
            ("Juana Pérez", "JUANA PEREZ, Juana Pe\u0301rez", "X, X"),
            ("Juana Pérez", "ñandú Jua\u200bna Pérez ñ", "ñandú X ñ"),
            ("Straße AG", "in STRASSE AG", "in X"),
            ("A&B", "from a&b.", "from X."),
        ]
        for value, text, expected in cases:
            with self.subTest(value=value):
                vault = TokenVault()
                vault.remember_redacted(value)
                scrubber = TextScrubber(vault, "X")
                self.assertEqual(scrubber.scrub(text, TextSettings()), expected)

    def test_protected_relation_in_text(self):
        """What a relation hides must not leave through a note."""
        self._create_policy("res.partner.bank", {"account_number": "redact"})
        self.env["ai.privacy.rule"].create(
            {
                "policy_id": self.policy.id,
                "field_id": self.env["ir.model.fields"]
                ._get("res.partner", "bank_ids")
                .id,
                "action": "block",
            }
        )
        self.env["res.partner.bank"].create(
            {"partner_id": self.partner.id, "account_number": "8877665544"}
        )
        self.partner.comment = "Account 8877665544"
        row = self._sanitize(self.partner, "comment")["records"][0]
        self.assertEqual(row["comment"], "Account [REDACTED]")

    def test_custom_field_access(self):
        """Models may restrict fields without groups, e.g. tasks to portal users."""

        def _has_field_access(records, field, operation):
            return field.name != "ref"

        self.partner.ref = "R1"
        with patch.object(
            self.env.registry["res.partner"], "_has_field_access", _has_field_access
        ):
            row = self._sanitize(self.partner, "ref", "name")["records"][0]
        self.assertNotIn("ref", row)
        self.assertIn("name", row)

    def test_text_is_audited(self):
        key = self._sanitize(self.partner, "name")["session_key"]
        self.Engine.sanitize_text("Acme Secreta SL", key, context_source="mcp")
        log = self.env["ai.privacy.audit"].search([], limit=1)
        self.assertEqual(log.operation, "sanitize")
        self.assertEqual(log.context_source, "mcp")
        self.assertEqual(log.action_count, 1)

    def test_autovacuum(self):
        key = self._sanitize(self.partner, "name")["session_key"]
        session = self.env["ai.privacy.session"]._get_valid_session_record(key)
        log = self.env["ai.privacy.audit"].search([], limit=1)
        past = fields.Datetime.now() - timedelta(days=400)
        session.expire_at = past
        self.env.cr.execute(
            "UPDATE ai_privacy_audit SET create_date = %s WHERE id = %s",
            (past, log.id),
        )
        self.env.invalidate_all()
        self.assertEqual(session.browse()._gc_expired(), (1, False))
        self.assertEqual(log.browse()._gc_old(), (1, False))
        self.assertFalse(session.exists())
        self.assertFalse(log.exists())

    def test_mapping_keys(self):
        run = SanitizeRun(self.env, TokenVault())
        run.start_record(self.partner)
        self.Engine._register_known_values(self.partner, run)
        result = {}
        value = {"Acme Secreta SL": {"ceo@acme-secreta.test": ["Acme Secreta SL", 1]}}
        self.Engine._put_structured(result, "json", value, run)
        self.Engine._scrub_texts(run)
        self.assertEqual(
            result, {"json": {"[NAME_01]": {"[REDACTED]": ["[NAME_01]", 1]}}}
        )

    def test_unusual_separators(self):
        self.partner.name = "C++ 12345678Z"
        self.partner.comment = "About C++ 12345678Z and c12345678z"
        row = self._sanitize(self.partner, "comment")["records"][0]
        self.assertEqual(row["comment"], "About [NAME_01] and [NAME_01]")

    def test_markdown_escapes(self):
        key = self._sanitize(self.partner, "name")["session_key"]
        for text in (r"[NAME\_01]", r"\[NAME\_01\]", r"\[NAME_01\]"):
            with self.subTest(text=text):
                self.assertEqual(
                    self.Engine.restore_response(text, key), "Acme Secreta SL"
                )
                # Whatever can be restored must not be forged either.
                self.assertEqual(
                    self.Engine.sanitize_text(f"Hi {text}", key), "Hi (NAME_01)"
                )

    def test_markdown_escapes_in_prefix(self):
        self.policy.rule_ids.filtered(
            lambda rule: rule.field_name == "name"
        ).token_prefix = "MY_NAME"
        key = self._sanitize(self.partner, "name")["session_key"]
        self.assertEqual(
            self.Engine.restore_response(r"[MY\_NAME\_01]", key), "Acme Secreta SL"
        )

    def test_restore_is_batched(self):
        partners = self.env["res.partner"].create(
            [{"name": f"Batch {i}"} for i in range(50)]
        )
        result = self._sanitize(partners, "name")
        text = " ".join(row["name"] for row in result["records"])
        self.env.invalidate_all()
        before = self.env.cr.sql_log_count
        restored = self.Engine.restore_response(text, result["session_key"])
        self.assertEqual(restored, " ".join(partners.mapped("name")))
        self.assertLess(self.env.cr.sql_log_count - before, 25)

    def test_rpc_arguments(self):
        ids = self.partner.ids
        for args in (
            ["res.partner", "1"],
            ["res.partner", None],
            ["res.partner", ["1"]],
            ["res.partner", [True]],
            ["res.partner", ids, "name"],
            ["res.partner", ids, [1]],
            ["res.partner", ids, ["nmae"]],
        ):
            with self.subTest(args=args), self.assertRaises(UserError):
                call_kw(self.Engine, "sanitize", args, {})
        with self.assertRaises(AccessError):
            call_kw(self.Engine, "sanitize_records", [ids], {})
