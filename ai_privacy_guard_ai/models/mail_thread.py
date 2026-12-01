# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import models

from ..tools.turn_session import get_or_create_turn


class MailThreadPrivacy(models.AbstractModel):
    _inherit = "mail.thread"

    def _ai_serialize_activities_data(self):
        raw = super()._ai_serialize_activities_data()
        if not raw:
            return raw
        turn, _ = get_or_create_turn(self.env)
        return turn.scrub_text(self.env, raw)

    def _ai_serialize_messages_data(self):
        raw = super()._ai_serialize_messages_data()
        if not raw:
            return raw
        turn, _ = get_or_create_turn(self.env)
        return turn.scrub_text(self.env, raw)
