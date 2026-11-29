# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools.text_scrubber import MIN_VALUE_LENGTH


class AiPrivacyTerm(models.Model):
    _name = "ai.privacy.term"
    _description = "AI Privacy Term"
    _order = "name, id"
    _check_company_auto = True

    name = fields.Char(
        string="Term",
        required=True,
        help="Nickname, project, code name... to be removed from free text.",
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Contact",
        ondelete="cascade",
        check_company=True,
        help="Contact the term refers to: it is replaced with the token of the "
        "contact, so that the AI knows who it is about. Otherwise it is redacted.",
    )
    company_id = fields.Many2one(
        "res.company",
        index=True,
        help="Leave empty to apply this term across all companies.",
    )
    active = fields.Boolean(default=True)

    @api.constrains("name")
    def _check_name(self):
        for term in self:
            if len(term.name.strip()) < MIN_VALUE_LENGTH:
                raise ValidationError(
                    self.env._(
                        "Terms must have at least %s characters.", MIN_VALUE_LENGTH
                    )
                )

    @api.model
    def _get_terms(self, companies):
        return self.sudo().search([("company_id", "in", [*companies.ids, False])])
