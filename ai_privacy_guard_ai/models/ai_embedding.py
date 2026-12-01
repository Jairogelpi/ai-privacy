# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import api, models

from ..tools.custom_provider import (
    request_custom_embeddings,
    resolve_custom_provider_config,
    should_use_custom_embedding,
)
from ..tools.turn_session import privacy_turn


class AiEmbeddingPrivacy(models.Model):
    _inherit = "ai.embedding"

    @api.model
    def _get_embeddings(self, input, model, mode):
        cleaned = []
        with privacy_turn(self.env) as turn:
            texts = []
            slots = []
            for item in input or ():
                if isinstance(item, dict):
                    copy_item = dict(item)
                    if isinstance(copy_item.get("title"), str) and copy_item["title"]:
                        slots.append((copy_item, "title"))
                        texts.append(copy_item["title"])
                    if isinstance(copy_item.get("content"), str) and copy_item.get(
                        "content"
                    ):
                        slots.append((copy_item, "content"))
                        texts.append(copy_item["content"])
                    cleaned.append(copy_item)
                else:
                    cleaned.append(item)
            if texts:
                for (obj, key), val in zip(
                    slots, turn.scrub_texts(self.env, texts), strict=True
                ):
                    obj[key] = str(val)

        cfg = resolve_custom_provider_config(
            self.env, agent_id=self.env.context.get("ai_privacy_agent_id")
        )
        if should_use_custom_embedding(cfg):
            return request_custom_embeddings(cfg, cleaned, model=model)
        return super()._get_embeddings(cleaned, model, mode)
