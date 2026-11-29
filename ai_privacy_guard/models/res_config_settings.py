# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools.policy_resolver import UNPROTECTED_PARAM
from .ai_privacy_audit import DEFAULT_RETENTION_DAYS
from .ai_privacy_session import DEFAULT_TTL_MINUTES


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ai_privacy_models_without_policy = fields.Selection(
        selection=[
            ("block", "Refuse to send them"),
            ("scrub", "Send them, scrubbing known values"),
        ],
        string="Models Without Policy",
        config_parameter=UNPROTECTED_PARAM,
        default="block",
        required=True,
    )
    ai_privacy_session_ttl_minutes = fields.Integer(
        string="Session Duration",
        config_parameter="ai_privacy_guard.session_ttl_minutes",
        default=DEFAULT_TTL_MINUTES,
    )
    ai_privacy_audit_retention_days = fields.Integer(
        string="Audit Retention",
        config_parameter="ai_privacy_guard.audit_retention_days",
        default=DEFAULT_RETENTION_DAYS,
    )

    @api.constrains("ai_privacy_session_ttl_minutes", "ai_privacy_audit_retention_days")
    def _check_ai_privacy_periods(self):
        for settings in self:
            periods = (
                settings.ai_privacy_session_ttl_minutes,
                settings.ai_privacy_audit_retention_days,
            )
            if min(periods) < 1:
                raise ValidationError(
                    self.env._("AI privacy periods must be strictly positive.")
                )
