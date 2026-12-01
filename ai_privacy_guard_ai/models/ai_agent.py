# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from lxml import etree

from odoo import api, fields, models

from ..tools.turn_session import privacy_turn


class AiAgentPrivacy(models.Model):
    _inherit = "ai.agent"

    ai_privacy_custom_model_id = fields.Many2one(
        "ai.privacy.llm.model",
        string="Custom AI Model",
        ondelete="set null",
        help=(
            "Optional custom OpenAI-compatible model (Anthropic, OpenRouter, "
            "Mistral, Groq, DeepSeek, Ollama, vLLM). Leave empty to use Odoo "
            "IAP or the company default custom model."
        ),
    )

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(
            view_id=view_id, view_type=view_type, **options
        )
        if view_type == "form" and not arch.xpath(
            ".//field[@name='ai_privacy_custom_model_id']"
        ):
            target = arch.xpath(".//sheet/notebook")
            if target:
                group = etree.Element("group")
                etree.SubElement(
                    group,
                    "field",
                    name="ai_privacy_custom_model_id",
                    placeholder="Odoo IAP (Default)",
                )
                target[0].addprevious(group)
        return arch, view

    def _generate_single_response(
        self,
        message,
        extra_instructions=None,
        schema=None,
        **completion_options,
    ):
        with privacy_turn(self.env):
            return super(
                AiAgentPrivacy,
                self.with_context(ai_privacy_agent_id=self.id),
            )._generate_single_response(
                message=message,
                extra_instructions=extra_instructions,
                schema=schema,
                **completion_options,
            )
