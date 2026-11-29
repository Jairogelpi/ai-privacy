# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from datetime import timedelta

from odoo import api, fields, models
from odoo.tools.constants import GC_UNLINK_LIMIT

from ..tools.params import get_positive_int

DEFAULT_RETENTION_DAYS = 180


class AiPrivacyAudit(models.Model):
    _name = "ai.privacy.audit"
    _description = "AI Privacy Audit Log"
    _order = "create_date desc, id desc"
    _rec_name = "session_ref"

    user_id = fields.Many2one(
        "res.users",
        required=True,
        readonly=True,
        # Deleting a user must not erase the trail of what they sent.
        ondelete="restrict",
    )
    company_id = fields.Many2one(
        "res.company",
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
        readonly=True,
        index=True,
        help="Truncated SHA-256 reference of the privacy session key.",
    )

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
        digest = session_key and self.env["ai.privacy.session"]._hash_key(session_key)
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
                "session_ref": digest and digest[:8],
            }
        )

    @api.autovacuum
    def _gc_old(self):
        days = get_positive_int(
            self.env, "ai_privacy_guard.audit_retention_days", DEFAULT_RETENTION_DAYS
        )
        cutoff = fields.Datetime.now() - timedelta(days=days)
        old_logs = self.sudo().search(
            [("create_date", "<", cutoff)], limit=GC_UNLINK_LIMIT
        )
        old_logs.unlink()
        return len(old_logs), len(old_logs) == GC_UNLINK_LIMIT  # done, remaining
