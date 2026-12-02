# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from urllib.parse import urlsplit

from odoo import api, fields, models
from odoo.exceptions import ValidationError

PARAM_ENABLED = "ai_privacy_guard_ai.custom_provider_enabled"
PARAM_URL = "ai_privacy_guard_ai.custom_provider_url"
PARAM_MODEL = "ai_privacy_guard_ai.custom_provider_model"
PARAM_API_KEY = "ai_privacy_guard_ai.custom_provider_api_key"
PARAM_API_MODE = "ai_privacy_guard_ai.custom_provider_api_mode"
PARAM_TIMEOUT = "ai_privacy_guard_ai.custom_provider_timeout"
PARAM_BLOCK_FILES = "ai_privacy_guard_ai.block_file_attachments"
DEFAULT_API_MODE = "chat_completions"
DEFAULT_TIMEOUT = 120


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ai_privacy_odoo_ai_custom_enabled = fields.Boolean(
        string="Use Custom Provider for Odoo AI",
        config_parameter=PARAM_ENABLED,
    )
    ai_privacy_odoo_ai_custom_url = fields.Char(
        string="Base URL",
        config_parameter=PARAM_URL,
    )
    ai_privacy_odoo_ai_custom_model = fields.Char(
        string="Model Override",
        config_parameter=PARAM_MODEL,
    )
    ai_privacy_odoo_ai_custom_api_key = fields.Char(
        string="Custom Provider API Key",
        config_parameter=PARAM_API_KEY,
    )
    ai_privacy_odoo_ai_custom_api_mode = fields.Selection(
        selection=[
            ("chat_completions", "OpenAI Chat Completions (/chat/completions)"),
            ("responses", "OpenAI Responses (/responses)"),
        ],
        string="API Format",
        config_parameter=PARAM_API_MODE,
        default=DEFAULT_API_MODE,
        required=True,
    )
    ai_privacy_odoo_ai_custom_timeout = fields.Integer(
        string="Custom Provider Timeout",
        config_parameter=PARAM_TIMEOUT,
        default=DEFAULT_TIMEOUT,
    )
    ai_privacy_odoo_ai_block_files = fields.Boolean(
        string="Block Binary File Attachments in AI Context",
        config_parameter=PARAM_BLOCK_FILES,
        default=True,
        help=(
            "Prevent binary files (PDFs, images, raw attachments) collected by "
            "Odoo AI context readers from being sent directly to the LLM."
        ),
    )

    @api.constrains("ai_privacy_odoo_ai_custom_url")
    def _check_ai_privacy_odoo_ai_custom_url(self):
        for settings in self.filtered("ai_privacy_odoo_ai_custom_url"):
            url = urlsplit(settings.ai_privacy_odoo_ai_custom_url.strip())
            if url.scheme not in ("http", "https") or not url.hostname:
                raise ValidationError(
                    self.env._(
                        "The custom Odoo AI provider URL must be an HTTP or HTTPS URL."
                    )
                )

    @api.constrains("ai_privacy_odoo_ai_custom_timeout")
    def _check_ai_privacy_odoo_ai_custom_timeout(self):
        for settings in self:
            if settings.ai_privacy_odoo_ai_custom_timeout < 1:
                raise ValidationError(
                    self.env._("The custom provider timeout must be strictly positive.")
                )
