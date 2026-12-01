# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from urllib.parse import urlsplit

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .res_config_settings import DEFAULT_API_MODE, DEFAULT_TIMEOUT


def _validate_http_url(env, raw_url: str, label: str):
    url = urlsplit((raw_url or "").strip())
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ValidationError(
            env._("%s must be a valid HTTP or HTTPS URL.", label)
        )


class AiPrivacyLlmModel(models.Model):
    _name = "ai.privacy.llm.model"
    _description = "Custom AI Model"
    _order = "sequence, id"
    _check_company_auto = True

    name = fields.Char(
        string="Display Name",
        required=True,
        help="Name shown in Odoo AI model selectors (e.g. Groq - Llama 3.3 70B).",
    )
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        index=True,
        help="Leave empty to share this model across all companies.",
    )
    base_url = fields.Char(
        string="Base URL",
        required=True,
        help=(
            "OpenAI-compatible API base URL "
            "(e.g. https://api.groq.com/openai/v1, https://openrouter.ai/api/v1, "
            "http://localhost:11434/v1)."
        ),
    )
    model_name = fields.Char(
        string="Model ID",
        required=True,
        help=(
            "Exact model identifier expected by the provider "
            "(e.g. openai/gpt-oss-120b, anthropic/claude-sonnet-4-5)."
        ),
    )
    api_key = fields.Char(
        string="API Key",
        groups="ai_privacy_guard.group_ai_privacy_manager",
        help="Optional for local providers such as Ollama or vLLM.",
    )
    api_mode = fields.Selection(
        selection=[
            ("chat_completions", "OpenAI Chat Completions (/chat/completions)"),
            ("responses", "OpenAI Responses (/responses)"),
        ],
        string="API Format",
        default=DEFAULT_API_MODE,
        required=True,
    )
    timeout = fields.Integer(
        string="Timeout (seconds)",
        default=DEFAULT_TIMEOUT,
        required=True,
    )
    is_default = fields.Boolean(
        string="Default Fallback for Odoo AI",
        default=False,
        help=(
            "When enabled, Odoo AI calls that do not pick a custom model directly "
            "(such as AI Fields or Server Actions) will also route to this model. "
            "Only one default model is active per company."
        ),
    )
    use_for_embeddings = fields.Boolean(
        string="Use for Embeddings (RAG)",
        default=False,
        help=(
            "Enable only if this endpoint (or the dedicated Embeddings Base URL) "
            "supports /embeddings. Leave unchecked for chat-only providers like Groq "
            "so Odoo falls back to native embeddings."
        ),
    )
    embedding_url = fields.Char(
        string="Embeddings Base URL",
        help="Optional separate OpenAI-compatible URL for /embeddings.",
    )
    embedding_model = fields.Char(
        string="Embeddings Model ID",
        help="Optional model ID for /embeddings (e.g. nomic-embed-text).",
    )
    embedding_api_key = fields.Char(
        string="Embeddings API Key",
        groups="ai_privacy_guard.group_ai_privacy_manager",
        help="Optional separate API key for the embeddings endpoint.",
    )

    @api.constrains("base_url")
    def _check_base_url(self):
        for rec in self:
            _validate_http_url(self.env, rec.base_url, self.env._("The Base URL"))

    @api.constrains("embedding_url")
    def _check_embedding_url(self):
        for rec in self.filtered("embedding_url"):
            _validate_http_url(
                self.env, rec.embedding_url, self.env._("The Embeddings Base URL")
            )

    @api.constrains("timeout")
    def _check_timeout(self):
        for rec in self:
            if rec.timeout < 1:
                raise ValidationError(
                    self.env._("The timeout must be strictly positive.")
                )

    def _unset_other_defaults(self):
        if self.env.context.get("skip_default_sync"):
            return
        for rec in self.filtered(lambda r: r.is_default and r.active):
            others = self.sudo().search(
                [
                    ("id", "!=", rec.id),
                    ("company_id", "=", rec.company_id.id or False),
                    ("is_default", "=", True),
                ]
            )
            if others:
                others.with_context(skip_default_sync=True).write({"is_default": False})

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._unset_other_defaults()
        self.env.registry.clear_cache()
        return records

    def write(self, vals):
        res = super().write(vals)
        if vals.get("is_default") or vals.get("active") or "company_id" in vals:
            self._unset_other_defaults()
        self.env.registry.clear_cache()
        return res

    def unlink(self):
        res = super().unlink()
        self.env.registry.clear_cache()
        return res

    def to_provider_config(self) -> dict:
        self.ensure_one()
        return {
            "url": (self.base_url or "").strip().rstrip("/"),
            "model": (self.model_name or "").strip(),
            "api_key": (self.api_key or "").strip(),
            "api_mode": self.api_mode or DEFAULT_API_MODE,
            "timeout": max(int(self.timeout or DEFAULT_TIMEOUT), 1),
            "use_for_embeddings": bool(self.use_for_embeddings),
            "embedding_url": (self.embedding_url or "").strip().rstrip("/"),
            "embedding_model": (self.embedding_model or "").strip(),
            "embedding_api_key": (self.embedding_api_key or "").strip(),
        }

    def action_test_connection(self):
        """Send a minimal ping to verify Base URL, API key, and Model ID."""
        self.ensure_one()
        from odoo.addons.ai.utils.llm_api_service import LLMApiService

        from ..tools.custom_provider import (
            request_chat_completions,
            request_responses_api,
        )

        cfg = self.to_provider_config()
        svc = LLMApiService(self.env, "openai")
        svc._ai_privacy_custom_cfg = cfg
        try:
            if cfg["api_mode"] == "responses":
                responses, _, _ = request_responses_api(
                    svc, cfg, cfg["model"], [], ["Reply with OK."], temperature=0
                )
            else:
                responses, _, _ = request_chat_completions(
                    svc, cfg, cfg["model"], [], ["Reply with OK."], temperature=0
                )
        except Exception as err:
            raise UserError(
                self.env._(
                    "Connection failed for %(name)s: %(err)s",
                    name=self.name,
                    err=err,
                )
            ) from err

        preview = (responses[0] if responses else "OK")[:120]
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Connection successful"),
                "message": self.env._(
                    "%(model)s responded: %(preview)s",
                    model=cfg["model"],
                    preview=preview,
                ),
                "type": "success",
                "sticky": False,
            },
        }
