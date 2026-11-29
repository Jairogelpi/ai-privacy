# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from urllib.parse import urlsplit

from odoo import api, fields, models
from odoo.exceptions import ValidationError

PARAM_URL = "ai_privacy_guard_ner.url"
PARAM_LANGUAGE = "ai_privacy_guard_ner.language"
PARAM_MIN_SCORE = "ai_privacy_guard_ner.min_score"
PARAM_TIMEOUT = "ai_privacy_guard_ner.timeout"
PARAM_FAILURE = "ai_privacy_guard_ner.failure"
DEFAULT_LANGUAGE = "es"
DEFAULT_MIN_SCORE = 0.5
DEFAULT_TIMEOUT = 120


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ai_privacy_ner_url = fields.Char(
        string="Entity Recognition Service",
        config_parameter=PARAM_URL,
    )
    ai_privacy_ner_language = fields.Char(
        string="Language",
        config_parameter=PARAM_LANGUAGE,
        default=DEFAULT_LANGUAGE,
    )
    ai_privacy_ner_min_score = fields.Float(
        string="Minimum Score",
        config_parameter=PARAM_MIN_SCORE,
        default=DEFAULT_MIN_SCORE,
    )
    ai_privacy_ner_timeout = fields.Integer(
        string="Timeout",
        config_parameter=PARAM_TIMEOUT,
        default=DEFAULT_TIMEOUT,
    )
    ai_privacy_ner_failure = fields.Selection(
        selection=[
            ("block", "Send nothing"),
            ("rules", "Send what the rules alone would"),
        ],
        string="If The Service Fails",
        config_parameter=PARAM_FAILURE,
        default="block",
        required=True,
    )

    @api.constrains("ai_privacy_ner_url")
    def _check_ai_privacy_ner_url(self):
        for settings in self.filtered("ai_privacy_ner_url"):
            url = urlsplit(settings.ai_privacy_ner_url)
            if url.scheme not in ("http", "https") or not url.hostname:
                raise ValidationError(
                    self.env._("The entity recognition service must be a HTTP URL.")
                )

    @api.constrains("ai_privacy_ner_min_score", "ai_privacy_ner_timeout")
    def _check_ai_privacy_ner_numbers(self):
        for settings in self:
            if not 0 < settings.ai_privacy_ner_min_score <= 1:
                raise ValidationError(
                    self.env._("The minimum score must be between 0 and 1.")
                )
            if settings.ai_privacy_ner_timeout < 1:
                raise ValidationError(
                    self.env._("The timeout must be strictly positive.")
                )
