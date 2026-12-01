# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import models

from ..tools.turn_session import privacy_turn


class AiComposerPrivacy(models.Model):
    _inherit = "ai.composer"

    def _get_initial_context(
        self,
        res_model=None,
        res_id=None,
        text_selection=None,
        text_of_editable=None,
        reference_image_path=None,
    ):
        with privacy_turn(self.env) as turn:
            parts = super()._get_initial_context(
                res_model=res_model,
                res_id=res_id,
                text_selection=text_selection,
                text_of_editable=text_of_editable,
                reference_image_path=reference_image_path,
            )
            texts = []
            slots = []
            for part in parts or ():
                if (
                    isinstance(part, dict)
                    and part.get("type") == "text"
                    and isinstance(part.get("text"), str)
                    and part["text"]
                ):
                    slots.append(part)
                    texts.append(part["text"])
            if texts:
                for part, scrubbed in zip(
                    slots, turn.scrub_texts(self.env, texts), strict=True
                ):
                    part["text"] = str(scrubbed)
            return parts
