# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from urllib.parse import urlsplit

from odoo import api, fields, models
from odoo.exceptions import ValidationError

PARAM_URL = "ai_privacy_guard_assistant.url"
PARAM_MODEL = "ai_privacy_guard_assistant.model"
PARAM_API_KEY = "ai_privacy_guard_assistant.api_key"
PARAM_TIMEOUT = "ai_privacy_guard_assistant.timeout"
DEFAULT_TIMEOUT = 120


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ai_privacy_assistant_url = fields.Char(
        string="AI Provider",
        config_parameter=PARAM_URL,
    )
    ai_privacy_assistant_model = fields.Char(
        string="AI Model",
        config_parameter=PARAM_MODEL,
    )
    ai_privacy_assistant_api_key = fields.Char(
        string="API Key",
        config_parameter=PARAM_API_KEY,
    )
    ai_privacy_assistant_timeout = fields.Integer(
        string="Answer Timeout",
        config_parameter=PARAM_TIMEOUT,
        default=DEFAULT_TIMEOUT,
    )

    @api.constrains("ai_privacy_assistant_url")
    def _check_ai_privacy_assistant_url(self):
        for settings in self.filtered("ai_privacy_assistant_url"):
            url = urlsplit(settings.ai_privacy_assistant_url)
            if url.scheme not in ("http", "https") or not url.hostname:
                raise ValidationError(self.env._("The AI provider must be a HTTP URL."))

    @api.constrains("ai_privacy_assistant_timeout")
    def _check_ai_privacy_assistant_timeout(self):
        for settings in self:
            if settings.ai_privacy_assistant_timeout < 1:
                raise ValidationError(
                    self.env._("The answer timeout must be strictly positive.")
                )
