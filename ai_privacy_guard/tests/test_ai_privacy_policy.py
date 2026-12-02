# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from psycopg2 import IntegrityError

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install")
class TestAiPrivacyPolicy(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Policy = cls.env["ai.privacy.policy"]
        cls.Rule = cls.env["ai.privacy.rule"]
        cls.partner_model = cls.env["ir.model"]._get("res.partner")
        cls.field_name = cls.env["ir.model.fields"]._get("res.partner", "name")
        cls.field_vat = cls.env["ir.model.fields"]._get("res.partner", "vat")
        cls.field_lat = cls.env["ir.model.fields"]._get(
            "res.partner", "partner_latitude"
        )
        # Archive shipped preset policies so test policies have a clean slate.
        cls.Policy.search([]).write({"active": False})

    def test_token_prefix_default_computed(self):
        policy = self.Policy.create(
            {"name": "Test Prefix", "model_id": self.partner_model.id}
        )
        rule = self.Rule.create(
            {
                "policy_id": policy.id,
                "field_id": self.field_lat.id,
                "action": "pseudonymize",
            }
        )
        self.assertEqual(rule.token_prefix, "PARTNER_LATITUDE")

    def test_scale_rejected_on_char_field(self):
        policy = self.Policy.create(
            {"name": "Test Scale", "model_id": self.partner_model.id}
        )
        with self.assertRaises(ValidationError):
            self.Rule.create(
                {
                    "policy_id": policy.id,
                    "field_id": self.field_vat.id,
                    "action": "scale",
                }
            )

    def test_generalize_rejected_on_char_and_bad_bucket(self):
        policy = self.Policy.create(
            {"name": "Test Generalize", "model_id": self.partner_model.id}
        )
        with self.assertRaises(ValidationError):
            self.Rule.create(
                {
                    "policy_id": policy.id,
                    "field_id": self.field_vat.id,
                    "action": "generalize",
                }
            )
        with self.assertRaises(ValidationError):
            self.Rule.create(
                {
                    "policy_id": policy.id,
                    "field_id": self.field_lat.id,
                    "action": "generalize",
                    "bucket_size": 0.0,
                }
            )

    def test_duplicate_active_policy_rejected(self):
        first = self.Policy.create(
            {"name": "First Global", "model_id": self.partner_model.id}
        )
        with self.assertRaises(ValidationError):
            self.Policy.create(
                {"name": "Second Global", "model_id": self.partner_model.id}
            )
        first.active = False
        second = self.Policy.create(
            {"name": "Replacement Global", "model_id": self.partner_model.id}
        )
        self.assertTrue(second.active)

    def test_invalid_token_prefix_rejected(self):
        policy = self.Policy.create(
            {"name": "Test Token Prefix", "model_id": self.partner_model.id}
        )
        with self.assertRaises(ValidationError):
            self.Rule.create(
                {
                    "policy_id": policy.id,
                    "field_id": self.field_name.id,
                    "action": "pseudonymize",
                    "token_prefix": "123_INVALID",
                }
            )

    def test_duplicate_rule_same_field_db_constraint(self):
        policy = self.Policy.create(
            {"name": "Test Unique Field", "model_id": self.partner_model.id}
        )
        self.Rule.create(
            {
                "policy_id": policy.id,
                "field_id": self.field_vat.id,
                "action": "redact",
            }
        )
        with (
            mute_logger("odoo.sql_db"),
            self.assertRaises(IntegrityError),
            self.cr.savepoint(),
        ):
            self.Rule.create(
                {
                    "policy_id": policy.id,
                    "field_id": self.field_vat.id,
                    "action": "block",
                }
            )

    def test_copy_policy(self):
        policy = self.env.ref("ai_privacy_guard.preset_policy_res_partner")
        copy = policy.copy()
        self.assertFalse(copy.active)
        self.assertNotEqual(copy.name, policy.name)
        self.assertEqual(
            set(copy.rule_ids.mapped("field_name")),
            set(policy.rule_ids.mapped("field_name")),
        )
        self.assertEqual(policy.copy({"name": "Mine"}).name, "Mine")

    @mute_logger("odoo.sql_db")
    def test_unique_active_policy_in_database(self):
        """A concurrent transaction is not seen by the Python constraint."""
        policy = self.env.ref("ai_privacy_guard.preset_policy_res_partner")
        policy.active = True
        copy = policy.copy()
        self.env.flush_all()
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.env.cr.execute(
                "UPDATE ai_privacy_policy SET active = TRUE WHERE id = %s", (copy.id,)
            )
            # What happens on commit.
            self.env.cr.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_replace_policy(self):
        """Replacing a policy must not depend on the order of the queries."""
        policy = self.env.ref("ai_privacy_guard.preset_policy_res_partner")
        policy.active = True
        copy = policy.copy()
        policy.active = False
        copy.active = True
        self.env.flush_all()
        self.env.cr.execute("SET CONSTRAINTS ALL IMMEDIATE")
        self.env.cr.execute("SET CONSTRAINTS ALL DEFERRED")
        self.assertTrue(copy.active)

    def test_settings(self):
        settings = self.env["res.config.settings"].create(
            {
                "ai_privacy_models_without_policy": "scrub",
                "ai_privacy_session_ttl_minutes": 5,
            }
        )
        settings.execute()
        get_param = self.env["ir.config_parameter"].sudo().get_str
        self.assertEqual(get_param("ai_privacy_guard.models_without_policy"), "scrub")
        self.assertEqual(self.env["ai.privacy.session"]._get_ttl_minutes(), 5)
        with self.assertRaises(ValidationError):
            settings.ai_privacy_session_ttl_minutes = 0

    def test_load_recommended_policies(self):
        self.Policy.search([]).write({"active": False})
        res = self.Policy.action_load_recommended_policies()
        self.assertEqual(res["params"]["type"], "success")
        partner_policy = self.Policy.search(
            [("model", "=", "res.partner"), ("active", "=", True)], limit=1
        )
        self.assertTrue(partner_policy)
        self.assertTrue(partner_policy.rule_ids)
        # Idempotent second call creates nothing new
        res2 = self.Policy.action_load_recommended_policies()
        self.assertEqual(res2["params"]["type"], "info")
