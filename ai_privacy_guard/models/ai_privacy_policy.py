# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class AiPrivacyPolicy(models.Model):
    _name = "ai.privacy.policy"
    _description = "AI Privacy Policy"
    _order = "name, id"

    name = fields.Char(required=True)
    model_id = fields.Many2one(
        "ir.model",
        required=True,
        ondelete="cascade",
        domain=[("transient", "=", False)],
    )
    model = fields.Char(
        related="model_id.model",
        string="Model Name",
        store=True,
        index=True,
        readonly=True,
    )
    company_id = fields.Many2one(
        "res.company",
        index=True,
        help="Leave empty to apply this policy across all companies.",
    )
    active = fields.Boolean(default=True)
    mode = fields.Selection(
        selection=[
            ("denylist", "Deny list (only listed fields are masked)"),
            ("allowlist", "Allow list (unlisted fields are blocked)"),
        ],
        default="denylist",
        required=True,
    )
    apply_on_free_text = fields.Boolean(
        string="Scan Free Text",
        default=True,
        help="Replace known sensitive values found inside unmasked text "
        "or HTML fields.",
    )
    extended_detection = fields.Boolean(
        default=True,
        help="Also replace partial names, typos, common nicknames, and what looks "
        "like personal data of people who are not registered.",
    )
    rule_ids = fields.One2many(
        "ai.privacy.rule",
        "policy_id",
        copy=True,
    )
    rule_count = fields.Integer(compute="_compute_rule_count")

    # The Python constraint fails earlier, but does not see other transactions.
    # Deferred, so that a policy can be replaced in a single transaction.
    _active_model_excl = models.Constraint(
        "EXCLUDE USING btree (model_id WITH =, (COALESCE(company_id, 0)) WITH =) "
        "WHERE (active IS TRUE) DEFERRABLE INITIALLY DEFERRED",
        "Only one active AI privacy policy is allowed per model and company.",
    )

    @api.depends("rule_ids")
    def _compute_rule_count(self):
        for policy in self:
            policy.rule_count = len(policy.rule_ids)

    @api.constrains("model_id", "company_id", "active")
    def _check_unique_active_policy(self):
        for policy in self.filtered("active"):
            domain = [
                ("id", "!=", policy.id),
                ("model_id", "=", policy.model_id.id),
                ("company_id", "=", policy.company_id.id or False),
            ]
            # The conflict may be with a policy the user cannot see.
            if self.sudo().search_count(domain, limit=1):
                raise ValidationError(
                    self.env._(
                        "Only one active AI privacy policy is allowed per model "
                        "and company."
                    )
                )

    @api.constrains("model_id", "rule_ids")
    def _check_rules_model(self):
        for policy in self:
            invalid_rules = policy.rule_ids.filtered(
                lambda r: r.field_id.model_id != policy.model_id
            )
            if invalid_rules:
                raise ValidationError(
                    self.env._(
                        "All rules must reference fields belonging to model %s.",
                        policy.model_id.display_name,
                    )
                )

    def copy_data(self, default=None):
        default = default or {}
        vals_list = super().copy_data(default=default)
        for policy, vals in zip(self, vals_list, strict=True):
            if "name" not in default:
                vals["name"] = self.env._("%s (copy)", policy.name)
            if "active" not in default:
                # There can only be one active policy per model and company.
                vals["active"] = False
        return vals_list

    def action_open_preview(self):
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "ai_privacy_guard.privacy_preview",
            "name": self.env._("AI Privacy Live Preview"),
            "context": {"default_model": self.model},
        }
