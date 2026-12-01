# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import models

from ..tools.message_scrubber import scrub_structured_value
from ..tools.turn_session import (
    CONTEXT_SOURCE_MCP,
    has_active_turn,
    scoped_privacy_turn,
)


class IrActionsServerPrivacy(models.Model):
    _inherit = "ir.actions.server"

    def _ai_tool_run(self, records, arguments, tools_context):
        """Protect MCP and standalone AI tool executions with Privacy Guard."""
        if has_active_turn(self.env):
            return super()._ai_tool_run(records, arguments, tools_context)

        scope_key = f"mcp:{self.env.uid}:{self.env.company.id}"
        with scoped_privacy_turn(
            self.env, scope_key, context_source=CONTEXT_SOURCE_MCP
        ) as turn:
            restored_args = turn.restore_structured(self.env, arguments)
            result = super()._ai_tool_run(records, restored_args, tools_context)
            return scrub_structured_value(self.env, turn, result)
