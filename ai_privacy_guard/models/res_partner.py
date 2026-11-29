# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import api, models
from odoo.tools import SQL

from ..tools.folding import latin_folding_table

# The index is only used by queries with this very expression.
FOLDED_NAME = "lower(translate(name, '{}', '{}'))".format(*latin_folding_table())


class ResPartner(models.Model):
    _inherit = "res.partner"

    _ai_privacy_folded_name_idx = models.Index(f"(({FOLDED_NAME}))")

    @api.model
    def _ai_privacy_search_names(self, names):
        """Return the contacts with any of the names, which are already folded."""
        self.flush_model(["name"])
        # Long texts have thousands of candidates, for which the planner would
        # rather fold the name of every contact: OFFSET makes it use the index.
        query = SQL(
            """
            SELECT partner.id
              FROM unnest(%s) AS candidate(name)
              JOIN LATERAL (
                       SELECT id
                         FROM res_partner
                        WHERE %s = candidate.name
                       OFFSET 0
                   ) partner ON TRUE
            """,
            list(names),
            SQL(FOLDED_NAME.replace("(name,", "(res_partner.name,")),
        )
        return self.browse(res_id for (res_id,) in self.env.execute_query(query))
