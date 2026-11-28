# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import hashlib
from datetime import timedelta

from odoo import api, fields, models

DEFAULT_RETENTION_DAYS = 180


class AiPrivacyAudit(models.Model):
    _name = "ai.privacy.audit"
    _description = "AI Privacy Audit Log"
    _order = "create_date desc, id desc"

    user_id = fields.Many2one(
        "res.users",
        string="User",
        required=True,
        readonly=True,
        ondelete="cascade",
    )
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        readonly=True,
        ondelete="set null",
    )
    operation = fields.Selection(
        selection=[
            ("sanitize", "Sanitize"),
            ("restore", "Restore"),
        ],
        required=True,
        readonly=True,
    )
    model_name = fields.Char(readonly=True, index=True)
    res_count = fields.Integer(string="Record Count", readonly=True)
    fields_masked = fields.Json(readonly=True)
    action_count = fields.Integer(readonly=True)
    context_source = fields.Selection(
        selection=[
            ("api", "API"),
            ("mcp", "MCP"),
            ("oca_ai", "OCA AI"),
            ("manual_preview", "Manual preview"),
        ],
        default="api",
        required=True,
        readonly=True,
    )
    session_ref = fields.Char(
        string="Session Ref",
        readonly=True,
        index=True,
        help="Truncated SHA-256 reference of the privacy session key.",
    )

    @api.model
    def _hash_session_key(self, session_key):
        if not session_key:
            return False
        return hashlib.sha256(session_key.encode("utf-8")).hexdigest()[:8]

    @api.model
    def _log_event(
        self,
        *,
        operation,
        model_name,
        res_count,
        fields_masked,
        action_count,
        context_source="api",
        session_key=None,
    ):
        valid_sources = {k for k, _label in self._fields["context_source"].selection}
        source = context_source if context_source in valid_sources else "api"
        return self.sudo().create(
            {
                "user_id": self.env.uid,
                "company_id": self.env.company.id,
                "operation": operation,
                "model_name": model_name or False,
                "res_count": res_count,
                "fields_masked": fields_masked or {},
                "action_count": action_count,
                "context_source": source,
                "session_ref": self._hash_session_key(session_key),
            }
        )

    @api.model
    def _gc_old(self):
        raw = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("ai_privacy_guard.audit_retention_days", DEFAULT_RETENTION_DAYS)
        )
        try:
            days = int(raw)
        except (TypeError, ValueError):
            days = DEFAULT_RETENTION_DAYS
        days = max(days, 1)
        cutoff = fields.Datetime.now() - timedelta(days=days)
        old_logs = self.sudo().search([("create_date", "<", cutoff)])
        if old_logs:
            old_logs.unlink()
        return True
