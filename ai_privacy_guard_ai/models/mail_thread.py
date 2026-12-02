# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import models

from ..tools.turn_session import CONTEXT_SOURCE, SanitizedStr, get_or_create_turn


class MailThreadPrivacyAI(models.AbstractModel):
    _inherit = "mail.thread"

    def _ai_privacy_seed_thread(self):
        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)
        if self and self.ids and isinstance(self.id, int):
            self.env["ai.privacy.engine"].sanitize_records(
                self,
                field_names=[],
                session_key=key,
                context_source=CONTEXT_SOURCE,
            )
        return turn

    def _ai_serialize_activities_data(self):
        turn = self._ai_privacy_seed_thread()
        raw = super()._ai_serialize_activities_data()
        return SanitizedStr(turn.scrub_text(self.env, raw)) if raw else raw

    def _ai_serialize_messages_data(self):
        turn = self._ai_privacy_seed_thread()
        raw = super()._ai_serialize_messages_data()
        return SanitizedStr(turn.scrub_text(self.env, raw)) if raw else raw

    def _ai_initialise_context(
        self, caller_component, text_selection=None, front_end_info=None
    ):
        context = super()._ai_initialise_context(
            caller_component,
            text_selection=text_selection,
            front_end_info=front_end_info,
        )
        return [
            SanitizedStr(item) if isinstance(item, str) else item for item in context
        ]
