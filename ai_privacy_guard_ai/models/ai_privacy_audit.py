# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import fields, models


class AiPrivacyAudit(models.Model):
    _inherit = "ai.privacy.audit"

    context_source = fields.Selection(
        selection_add=[
            ("odoo_ai", "Odoo AI"),
            ("odoo_mcp", "Odoo MCP"),
        ],
        ondelete={"odoo_ai": "set default", "odoo_mcp": "set default"},
    )
