# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import Command, api, fields, models
from odoo.exceptions import ValidationError

from ..tools.recommended_policies import RECOMMENDED_POLICIES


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

    @api.model
    def _build_recommended_rule_cmds(self, model_name, rules):
        get_field = self.env["ir.model.fields"]._get
        cmds = []
        for fname, action, prefix in rules:
            field_rec = get_field(model_name, fname)
            if not field_rec:
                continue
            vals = {"field_id": field_rec.id, "action": action}
            if prefix:
                vals["token_prefix"] = prefix
            cmds.append(Command.create(vals))
        return cmds

    @api.model
    def action_load_recommended_policies(self):
        """Create recommended policies for installed models that lack one."""
        self.check_access("create")
        IrModel = self.env["ir.model"].sudo()
        created = self.browse()
        for spec in RECOMMENDED_POLICIES:
            model_rec = IrModel.search([("model", "=", spec["model"])], limit=1)
            if not model_rec:
                continue
            if self.sudo().search_count(
                [
                    ("model_id", "=", model_rec.id),
                    ("company_id", "in", [self.env.company.id, False]),
                    ("active", "=", True),
                ],
                limit=1,
            ):
                continue
            rule_cmds = self._build_recommended_rule_cmds(spec["model"], spec["rules"])
            if not rule_cmds:
                continue
            created |= self.create(
                {
                    "name": spec["name"],
                    "model_id": model_rec.id,
                    "company_id": self.env.company.id,
                    "mode": spec["mode"],
                    "rule_ids": rule_cmds,
                }
            )
        message = (
            self.env._("Created %s recommended AI privacy policies.", len(created))
            if created
            else self.env._(
                "All installed recommended models already have an active policy."
            )
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Recommended Policies"),
                "message": message,
                "type": "success" if created else "info",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }
