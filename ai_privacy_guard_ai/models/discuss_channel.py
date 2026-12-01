# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json
import random

from odoo import api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.mail.tools.discuss import Store


class DiscussChannelPrivacyAI(models.Model):
    _inherit = "discuss.channel"

    ai_privacy_caller_component = fields.Char(groups=fields.NO_ACCESS)
    ai_privacy_record_model = fields.Char(groups=fields.NO_ACCESS)
    ai_privacy_record_id = fields.Integer(groups=fields.NO_ACCESS)
    ai_privacy_text_selection = fields.Text(groups=fields.NO_ACCESS)
    ai_privacy_draft_json = fields.Text(groups=fields.NO_ACCESS)

    @api.model
    def _find_ai_composer(self, caller_component, record_model):
        Composer = self.env["ai.composer"].sudo()
        if record_model:
            found = Composer.search(
                [
                    ("interface_key", "=", caller_component),
                    ("focused_models", "in", record_model),
                ],
                limit=1,
                order="create_date DESC",
            )
            if found:
                return found
        return Composer.search(
            [
                ("interface_key", "=", caller_component),
                ("focused_models", "=", False),
            ],
            limit=1,
            order="create_date DESC",
        )

    @api.model
    def _inspect_draft_target(self, record_model, record_id, front_end_info):
        if not (record_model and record_model in self.env):
            return False, False
        original = (
            self.env[record_model].search([("id", "=", record_id)])
            if record_id
            else self.env[record_model]
        )
        has_thread = bool(original) and isinstance(
            self.env[record_model], self.pool["mail.thread"]
        )
        draft_json = False
        if not original and front_end_info:
            draft_json = (
                front_end_info
                if isinstance(front_end_info, str)
                else json.dumps(front_end_info, ensure_ascii=False, default=str)
            )
        return has_thread, draft_json

    @api.model
    def _sample_composer_prompts(self, ai_composer, caller_component, has_thread):
        prompts = list(ai_composer.available_prompts)
        if caller_component == "chatter_ai_button" and not has_thread:
            chatter_prompts = {
                self.env.ref(
                    "ai.ai_prompt_summarize_chatter", raise_if_not_found=False
                ),
                self.env.ref(
                    "ai.ai_prompt_write_followup_chatter", raise_if_not_found=False
                ),
            }
            prompts = [p for p in prompts if p not in chatter_prompts]
        return [p.name for p in random.sample(prompts, min(3, len(prompts)))]

    @api.model
    def create_ai_draft_channel(
        self,
        caller_component,
        channel_title=None,
        record_model=None,
        record_id=None,
        front_end_info=None,
        text_selection=None,
    ):
        """Create an AI draft channel without persisting cleartext record dumps."""
        ai_composer = self._find_ai_composer(caller_component, record_model)
        ai_agent = ai_composer.ai_agent
        if not ai_agent:
            raise AccessError(self.env._("AI not reachable, AI Agent not found."))

        channel_name = (
            self.env._("AI: %(name)s", name=channel_title)
            if channel_title
            else ai_agent.name
        )
        channel = ai_agent._create_ai_chat_channel(channel_name=channel_name)
        model_context = (
            [ai_composer.default_prompt] if ai_composer.default_prompt else []
        )
        has_thread, draft_json = self._inspect_draft_target(
            record_model, record_id, front_end_info
        )

        channel.sudo().write(
            {
                "ai_env_context": model_context,
                "ai_privacy_caller_component": caller_component or False,
                "ai_privacy_record_model": record_model or False,
                "ai_privacy_record_id": record_id or 0,
                "ai_privacy_text_selection": text_selection or False,
                "ai_privacy_draft_json": draft_json,
            }
        )
        return {
            "ai_channel_id": channel.id,
            "data": Store().add(channel).get_result(),
            "prompts": self._sample_composer_prompts(
                ai_composer, caller_component, has_thread
            ),
            "model_has_thread": has_thread,
        }
