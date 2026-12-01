# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import ast

from odoo import api, models
from odoo.exceptions import AccessError

from odoo.addons.ai.utils.ai_utils import add_binary_references, split_binary_fields
from odoo.addons.ai_privacy_guard.models.ai_privacy_engine import FORBIDDEN_MODELS
from odoo.addons.ai_privacy_guard.tools.policy_resolver import (
    PUBLIC_LABEL_MODELS,
    PolicyResolver,
)
from odoo.addons.ai_privacy_guard.tools.sanitize_run import REDACTED
from odoo.addons.ai_privacy_guard.tools.token_vault import TokenVault
from odoo.addons.ai_privacy_guard.tools.values import bucket_label

from ..tools.turn_session import get_or_create_turn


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


class AiToolPrivacy(models.AbstractModel):
    _inherit = "ai.tool"

    @api.model
    def _privacy_check_model_allowed(self, model_name, operation="read"):
        if model_name in FORBIDDEN_MODELS:
            raise AccessError(
                self.env._("Records of model %s cannot be accessed by AI.", model_name)
            )
        resolver = PolicyResolver(self.env, self.env.company)
        if operation == "read" and not resolver.is_sendable(model_name):
            raise AccessError(
                self.env._(
                    "Records of model %s cannot be sent without an AI privacy policy.",
                    model_name,
                )
            )
        self.env[model_name].check_access(operation)
        return resolver

    @api.model
    def _privacy_validate_read_group(self, resolver, model_name, groupby, aggregates):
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
    def _privacy_format_group_key(self, item, key, turn):
        if isinstance(item, models.BaseModel):
            if not item:
                return False
            if item._name in PUBLIC_LABEL_MODELS:
                return (item.id, item.display_name)
            res = self.env["ai.privacy.engine"].sanitize_records(
                item,
                field_names=["display_name"],
                session_key=key,
                context_source=turn.context_source,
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
        self, model_name, domain="", fields=None, offset=0, limit=None, order=None
    ):
        if model_name not in self.env or not self.env[model_name].has_access("read"):
            raise ValueError(
                f"The model '{model_name}' doesn't exist or is inaccessible"
            )
        self._privacy_check_model_allowed(model_name, operation="read")
        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)

        domain = turn.restore_text(self.env, domain) if domain else ""
        offset = offset or 0
        req_fields = fields or ["display_name"]
        limit = min(limit or self.SEARCH_DEFAULT_LIMIT, self.SEARCH_MAX_LIMIT)
        parsed_domain = self._parse_domain(model_name, domain)

        model = self.env[model_name]
        total_count = model.search_count(parsed_domain)
        read_fields, binary_fields = split_binary_fields(model, req_fields)
        records_rs = (
            model.search(parsed_domain, offset=offset, limit=limit, order=order)
            if total_count
            else model
        )
        sanitized = (
            self.env["ai.privacy.engine"].sanitize_records(
                records_rs,
                field_names=read_fields,
                session_key=key,
                context_source=turn.context_source,
            )["records"]
            if records_rs
            else []
        )
        if binary_fields and sanitized:
            add_binary_references(model, sanitized, binary_fields)

        result = {"records": sanitized, "total_count": total_count}
        if offset + limit < total_count:
            next_offset = offset + limit
            result["pagination"] = (
                f"Showing records {offset + 1}-{offset + len(sanitized)} "
                f"of {total_count}. Call again with offset={next_offset} "
                "for the next page."
            )
        return {
            "response": result,
            "summary": {
                "icon": "search",
                "text": self.env._("Searched records in %s", model._description),
            },
        }

    def _ai_tool_read_group(
        self,
        model_name,
        domain,
        groupby=None,
        aggregates=None,
        having="",
        offset=0,
        limit=None,
        order=None,
    ):
        if model_name not in self.env or not self.env[model_name].has_access("read"):
            raise ValueError(
                f"The model '{model_name}' doesn't exist or is inaccessible"
            )
        resolver = self._privacy_check_model_allowed(model_name, operation="read")
        agg_rules = self._privacy_validate_read_group(
            resolver, model_name, groupby, aggregates
        )
        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)

        restored_domain = turn.restore_text(self.env, domain) if domain else ""
        parsed_domain = self._parse_domain(model_name, restored_domain)
        parsed_having = ast.literal_eval(having) if having else ()
        limit = min(limit or self.READ_GROUP_DEFAULT_LIMIT, self.READ_GROUP_MAX_LIMIT)
        raw_groups = self.env[model_name]._read_group(
            parsed_domain,
            groupby or (),
            aggregates or (),
            parsed_having,
            offset or 0,
            limit,
            order or None,
        )
        session_data = self.env["ai.privacy.session"]._read_session(key)
        scale_factor = TokenVault(session_data).scale_factor
        gb_len = len(groupby or ())

        sanitized_groups = []
        for row in raw_groups:
            new_row = []
            for idx, item in enumerate(row):
                if idx < gb_len:
                    new_row.append(self._privacy_format_group_key(item, key, turn))
                else:
                    r_idx = idx - gb_len
                    rule = agg_rules[r_idx] if r_idx < len(agg_rules) else None
                    new_row.append(
                        _format_agg_value(item, rule, scale_factor, turn, self.env)
                    )
            sanitized_groups.append(tuple(new_row))
        return {
            "response": {"groups": sanitized_groups},
            "summary": {
                "icon": "bar_chart",
                "text": self.env._(
                    "Aggregated records in %s", self.env[model_name]._description
                ),
            },
        }

    def _ai_tool_update_records(
        self, tool_context, explanation, preview_menus, updates
    ):
        for upd in updates or ():
            if upd.get("model_name") in FORBIDDEN_MODELS:
                raise AccessError(
                    self.env._(
                        "Records of model %s cannot be modified by AI.",
                        upd["model_name"],
                    )
                )
        turn, _ = get_or_create_turn(self.env)
        restored_exp = turn.restore_text(self.env, explanation)
        restored_updates = turn.restore_structured(self.env, updates)
        return super()._ai_tool_update_records(
            tool_context, restored_exp, preview_menus, restored_updates
        )

    def _ai_tool_create_records(
        self, tool_context, explanation, preview_menu_id, model_name, values
    ):
        if model_name in FORBIDDEN_MODELS:
            raise AccessError(
                self.env._(
                    "Records of model %s cannot be created by AI.", model_name
                )
            )
        turn, _ = get_or_create_turn(self.env)
        restored_exp = turn.restore_text(self.env, explanation)
        restored_values = turn.restore_structured(self.env, values)
        res = super()._ai_tool_create_records(
            tool_context, restored_exp, preview_menu_id, model_name, restored_values
        )
        if isinstance(res, dict) and isinstance(res.get("response"), str):
            res = dict(res)
            res["response"] = str(turn.scrub_text(self.env, res["response"]))
        return res
