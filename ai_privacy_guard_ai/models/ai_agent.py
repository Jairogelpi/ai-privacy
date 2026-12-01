# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json

from odoo import api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.ai_privacy_guard.models.ai_privacy_engine import FORBIDDEN_MODELS
from odoo.addons.ai_privacy_guard.tools.policy_resolver import (
    PUBLIC_LABEL_MODELS,
    PolicyResolver,
)
from odoo.addons.ai_privacy_guard.tools.sanitize_run import REDACTED
from odoo.addons.ai_privacy_guard.tools.token_vault import TokenVault
from odoo.addons.ai_privacy_guard.tools.values import bucket_label

from ..tools.turn_session import (
    CONTEXT_SOURCE,
    SanitizedStr,
    get_or_create_turn,
    privacy_turn,
)


def _format_agg_value(item, rule, scale_factor, turn, env):
    if rule and rule.protects and isinstance(item, int | float):
        if rule.action == "scale":
            return round(item * scale_factor, 2)
        if rule.action == "generalize":
            return bucket_label(item, rule.bucket_size)
        return REDACTED
    if isinstance(item, str):
        return str(turn.scrub_text(env, item))
    return item


class AiAgentPrivacy(models.Model):
    _inherit = "ai.agent"

    @api.model
    def _get_llm_model_selection(self):
        selection = list(super()._get_llm_model_selection())
        if "ai.privacy.llm.model" in self.env:
            domain = [("company_id", "in", [self.env.company.id, False])]
            custom_models = self.env["ai.privacy.llm.model"].sudo().search(domain)
            for cm in custom_models:
                selection.append((f"custom:{cm.id}", f"{cm.name} (Custom)"))
        return selection

    llm_model = fields.Selection(selection="_get_llm_model_selection")

    def _get_provider(self):
        self.ensure_one()
        if (self.llm_model or "").startswith("custom:"):
            return "openai"
        return super()._get_provider()

    def _generate_response(self, prompt, chat_history=None, extra_system_context=""):
        with privacy_turn(self.env):
            return super()._generate_response(
                prompt=prompt,
                chat_history=chat_history,
                extra_system_context=extra_system_context,
            )

    def _generate_response_for_channel(self, mail_message, channel):
        with privacy_turn(self.env):
            return super()._generate_response_for_channel(mail_message, channel)

    def _channel_record_context(self, sudo_ch, turn):
        caller = sudo_ch.ai_privacy_caller_component
        model_name = sudo_ch.ai_privacy_record_model
        if model_name and model_name in self.env:
            res_id = sudo_ch.ai_privacy_record_id
            record = (
                self.env[model_name].search([("id", "=", res_id)])
                if res_id
                else self.env[model_name]
            )
            if res_id and not record:
                self.env[model_name].browse(res_id).check_access("read")
            return record._ai_initialise_context(
                caller,
                text_selection=sudo_ch.ai_privacy_text_selection or None,
                front_end_info=sudo_ch.ai_privacy_draft_json or None,
            )
        if caller == "html_field_text_select":
            scrubbed = turn.scrub_text(
                self.env, sudo_ch.ai_privacy_text_selection or ""
            )
            return [
                SanitizedStr(
                    f"The text that you will be rewritting is the following: {scrubbed}"
                )
            ]
        return []

    def _build_extra_system_context(self, discuss_channel):
        base_context = super()._build_extra_system_context(discuss_channel)
        sudo_ch = discuss_channel.sudo()
        if not sudo_ch.ai_privacy_caller_component:
            return base_context
        turn, _ = get_or_create_turn(self.env)
        turn.ensure_session(self.env)
        dynamic_parts = self._channel_record_context(sudo_ch, turn)
        parts = [p for p in (base_context, *dynamic_parts) if p]
        return SanitizedStr("\n".join(parts)) if parts else ""

    @api.model
    def _check_tool_model_allowed(self, model_name):
        resolver = PolicyResolver(self.env, self.env.company)
        if model_name in FORBIDDEN_MODELS:
            raise AccessError(
                self.env._("Records of model %s cannot be sent.", model_name)
            )
        if not resolver.is_sendable(model_name):
            raise AccessError(
                self.env._(
                    "Records of model %s cannot be sent without an AI privacy policy.",
                    model_name,
                )
            )
        self.env[model_name].check_access("read")
        return resolver

    @api.model
    def _validate_read_group_rules(self, resolver, model_name, groupby, aggregates):
        for gb in groupby or ():
            fname = gb.split(":")[0]
            rule = resolver.rule(model_name, fname)
            if rule and rule.action in ("block", "redact"):
                raise AccessError(
                    self.env._(
                        "Field '%(field)s' of model '%(model)s' cannot be grouped.",
                        field=fname,
                        model=model_name,
                    )
                )
        agg_rules = []
        for agg in aggregates or ():
            fname = agg.split(":")[0]
            rule = None if fname == "__count" else resolver.rule(model_name, fname)
            if rule and rule.action == "block":
                raise AccessError(
                    self.env._(
                        "Field '%(field)s' of model '%(model)s' is blocked.",
                        field=fname,
                        model=model_name,
                    )
                )
            agg_rules.append(rule)
        return agg_rules

    @api.model
    def _format_group_key(self, item, key, turn):
        if isinstance(item, models.BaseModel):
            if not item:
                return False
            if item._name in PUBLIC_LABEL_MODELS:
                return (item.id, item.display_name)
            res = self.env["ai.privacy.engine"].sanitize_records(
                item,
                field_names=["display_name"],
                session_key=key,
                context_source=CONTEXT_SOURCE,
            )
            label = (
                res["records"][0].get("display_name", REDACTED)
                if res["records"]
                else REDACTED
            )
            return (item.id, label)
        if isinstance(item, str):
            return str(turn.scrub_text(self.env, item))
        return item

    def _ai_tool_search(
        self,
        model_name,
        domain="",
        fields: list[str] | None = None,
        offset: int = 0,
        limit: int | None = None,
        order: str | None = None,
    ):
        try:
            parsed_domain = json.loads(domain) if domain else []
        except json.JSONDecodeError as err:
            raise ValueError(f"Invalid JSON format for custom domain: {err}") from err

        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)
        self._check_tool_model_allowed(model_name)
        records = self.env[model_name].search(
            parsed_domain, offset=offset, limit=limit, order=order
        )
        return self.env["ai.privacy.engine"].sanitize_records(
            records,
            field_names=fields,
            session_key=key,
            context_source=CONTEXT_SOURCE,
        )["records"]

    def _ai_tool_read_group(
        self,
        model_name,
        domain,
        groupby: list[str] = (),
        aggregates: list[str] = (),
        having: str = "[]",
        offset: int = 0,
        limit: int | None = None,
        order: str | None = None,
    ):
        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)
        resolver = self._check_tool_model_allowed(model_name)
        agg_rules = self._validate_read_group_rules(
            resolver, model_name, groupby, aggregates
        )
        raw_groups = super()._ai_tool_read_group(
            model_name,
            domain,
            list(groupby),
            list(aggregates),
            having,
            offset,
            limit,
            order,
        )
        session_data = self.env["ai.privacy.session"]._read_session(key)
        scale_factor = TokenVault(session_data).scale_factor
        gb_len = len(groupby or ())

        sanitized_groups = []
        for row in raw_groups:
            new_row = []
            for idx, item in enumerate(row):
                if idx < gb_len:
                    new_row.append(self._format_group_key(item, key, turn))
                else:
                    r_idx = idx - gb_len
                    rule = agg_rules[r_idx] if r_idx < len(agg_rules) else None
                    new_row.append(
                        _format_agg_value(item, rule, scale_factor, turn, self.env)
                    )
            sanitized_groups.append(tuple(new_row))
        return sanitized_groups
