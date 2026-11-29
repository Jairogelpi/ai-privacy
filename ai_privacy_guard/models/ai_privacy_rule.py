# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import re

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools.field_types import DATE_TYPES, NUMERIC_TYPES, RELATIONAL_TYPES

TOKEN_PREFIX_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


class AiPrivacyRule(models.Model):
    _name = "ai.privacy.rule"
    _description = "AI Privacy Rule"
    _order = "field_name, id"

    policy_id = fields.Many2one(
        "ai.privacy.policy",
        required=True,
        ondelete="cascade",
    )
    model_id = fields.Many2one(
        related="policy_id.model_id",
        string="Model",
        readonly=True,
    )
    field_id = fields.Many2one(
        "ir.model.fields",
        required=True,
        ondelete="cascade",
    )
    field_name = fields.Char(
        related="field_id.name",
        store=True,
        readonly=True,
    )
    field_type = fields.Selection(
        related="field_id.ttype",
        readonly=True,
    )
    action = fields.Selection(
        selection=[
            ("allow", "Allow"),
            ("allow_label", "Allow ignoring the related policy"),
            ("block", "Block"),
            ("redact", "Redact"),
            ("pseudonymize", "Pseudonymize"),
            ("scale", "Scale (numbers)"),
            ("generalize", "Generalize (ranges)"),
        ],
        required=True,
        default="pseudonymize",
    )
    token_prefix = fields.Char(
        compute="_compute_token_prefix",
        store=True,
        readonly=False,
        help="Uppercase prefix used for reversible session tokens, e.g. PARTNER.",
    )
    bucket_size = fields.Float(
        default=1000.0,
        help="Bucket width used when generalizing numeric fields.",
    )

    _policy_field_uniq = models.Constraint(
        "UNIQUE(policy_id, field_id)",
        "A field can only appear once in the same privacy policy.",
    )

    @api.depends("field_id")
    def _compute_token_prefix(self):
        for rule in self:
            if not rule.field_id or not rule.field_id.name:
                rule.token_prefix = False
                continue
            cleaned = re.sub(r"[^A-Z0-9_]", "_", rule.field_id.name.upper())
            if not cleaned or not cleaned[0].isalpha():
                cleaned = f"F_{cleaned}" if cleaned else "TOKEN"
            rule.token_prefix = cleaned

    @api.constrains("policy_id", "field_id")
    def _check_field_model(self):
        for rule in self:
            if rule.field_id.model_id != rule.policy_id.model_id:
                raise ValidationError(
                    self.env._(
                        "Field '%(field)s' does not belong to model '%(model)s'.",
                        field=rule.field_id.name,
                        model=rule.policy_id.model_id.model,
                    )
                )

    @api.constrains("action", "field_id", "token_prefix", "bucket_size")
    def _check_action_compatibility(self):
        for rule in self:
            ttype = rule.field_id.ttype
            if rule.action == "allow_label" and ttype not in RELATIONAL_TYPES:
                raise ValidationError(
                    self.env._(
                        "Action 'Allow ignoring the related policy' is only supported "
                        "on relational fields."
                    )
                )
            if rule.action == "scale" and ttype not in NUMERIC_TYPES:
                raise ValidationError(
                    self.env._(
                        "Action 'Scale' is only supported on integer, float, or "
                        "monetary fields."
                    )
                )
            if rule.action == "generalize" and ttype not in NUMERIC_TYPES | DATE_TYPES:
                raise ValidationError(
                    self.env._(
                        "Action 'Generalize' is only supported on numeric, date, or "
                        "datetime fields."
                    )
                )
            if rule.action == "pseudonymize" and not TOKEN_PREFIX_RE.match(
                rule.token_prefix or ""
            ):
                raise ValidationError(
                    self.env._(
                        "Token prefix must start with an uppercase letter and "
                        "contain only A-Z, 0-9, and '_'."
                    )
                )
            if rule.action == "generalize" and rule.bucket_size <= 0:
                raise ValidationError(
                    self.env._(
                        "Bucket size must be strictly positive for 'Generalize'."
                    )
                )
