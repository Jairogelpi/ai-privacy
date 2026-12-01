# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import logging

from odoo import api, models
from odoo.exceptions import UserError

from odoo.addons.ai_privacy_guard.tools.params import get_positive_int

from ..tools.generic_people import trim_generic
from ..tools.ner_client import NerError, analyze
from .res_config_settings import (
    DEFAULT_LANGUAGE,
    DEFAULT_MIN_SCORE,
    DEFAULT_TIMEOUT,
    PARAM_FAILURE,
    PARAM_LANGUAGE,
    PARAM_MIN_SCORE,
    PARAM_TIMEOUT,
    PARAM_URL,
)

_logger = logging.getLogger(__name__)


class AiPrivacyEngine(models.AbstractModel):
    _inherit = "ai.privacy.engine"

    @api.model
    def _detect_entities_batch(self, texts):
        result = super()._detect_entities_batch(texts)
        params = self.env["ir.config_parameter"].sudo()
        url = params.get_str(PARAM_URL)
        # Codes, languages... are not worth the time it takes to analyze them.
        positions = [i for i, text in enumerate(texts) if len(text.split()) > 1]
        if not url or not positions:
            return result
        try:
            found = analyze(
                url,
                [texts[position] for position in positions],
                language=params.get_str(PARAM_LANGUAGE) or DEFAULT_LANGUAGE,
                min_score=float(
                    params.get_str(PARAM_MIN_SCORE) or DEFAULT_MIN_SCORE
                ),
                timeout=get_positive_int(self.env, PARAM_TIMEOUT, DEFAULT_TIMEOUT),
            )
        except NerError as err:
            if params.get_str(PARAM_FAILURE) != "rules":
                raise UserError(
                    self.env._(
                        "Nothing was sent: the entity recognition service could not "
                        "analyze the texts (%s).",
                        err,
                    )
                ) from err
            _logger.warning("Entity recognition failed, only rules apply: %s", err)
            return result
        for position, entities in zip(positions, found, strict=True):
            # First the rules, whose matches are exact.
            for start, end, kind in entities:
                if kind in ("PERSON", "USERNAME"):
                    start, end = trim_generic(texts[position], start, end)
                if start < end:
                    result[position].append((start, end, kind))
        return result
