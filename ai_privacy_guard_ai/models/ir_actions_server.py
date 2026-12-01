# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import models

from ..tools.turn_session import privacy_turn


class IrActionsServerPrivacyAI(models.Model):
    _inherit = "ir.actions.server"

    def _ai_action_run(self, record):
        with privacy_turn(self.env):
            return super()._ai_action_run(record)
