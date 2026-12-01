# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json

from odoo import api, models
from odoo.api import NewId

from odoo.addons.ai_privacy_guard.tools.policy_resolver import (
    PUBLIC_LABEL_MODELS,
    PolicyResolver,
)
from odoo.addons.ai_privacy_guard.tools.sanitize_run import REDACTED

from ..tools.turn_session import (
    CONTEXT_SOURCE,
    SanitizedStr,
    get_or_create_turn,
    privacy_turn,
)

RELATIONAL_AI_TYPES = (
    "many2many",
    "many2one",
    "many2one_reference",
    "one2many",
    "reference",
)


def _is_virtual(record_or_id) -> bool:
    rid = (
        record_or_id.id
        if isinstance(record_or_id, models.BaseModel)
        else record_or_id
    )
    return not rid or isinstance(rid, NewId)


def _record_company(record):
    if "company_id" in record._fields and record.company_id:
        return record.company_id
    return record.env.company


def _parse_frontend_dict(front_end_info):
    if isinstance(front_end_info, dict):
        return front_end_info
    if isinstance(front_end_info, str):
        try:
            maybe = json.loads(front_end_info)
            return maybe if isinstance(maybe, dict) else None
        except ValueError:
            return None
    return None


def _step_stopped(rule, kept: list[str], part: str) -> bool:
    if not (rule and rule.action in ("block", "redact")):
        return False
    if rule.action == "redact":
        kept.append(part)
    return True


def _prune_field_path(env, resolver, root_model: str, path: str) -> str | None:
    cur_model = root_model
    kept: list[str] = []
    for part in path.split("."):
        model_fields = env[cur_model]._fields if cur_model in env else {}
        if part not in model_fields:
            break
        if _step_stopped(resolver.rule(cur_model, part), kept, part):
            return ".".join(kept) if kept else None
        kept.append(part)
        cur_model = model_fields[part].comodel_name or cur_model
    return ".".join(kept) if kept else (path or None)


class BaseModelPrivacyAI(models.AbstractModel):
    _inherit = "base"

    def _ai_serialize_fields_data(self):
        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)
        engine = self.env["ai.privacy.engine"]
        if not self or _is_virtual(self):
            res = engine._odoo_ai_sanitize_virtual_record(
                self, session_key=key, context_source=CONTEXT_SOURCE
            )
        else:
            res = engine.sanitize_records(
                self, session_key=key, context_source=CONTEXT_SOURCE
            )
        row = res["records"][0] if res["records"] else {}
        return SanitizedStr(json.dumps(row, ensure_ascii=False, default=str))

    def _serialize_draft_or_record(self, turn, front_end_info):
        if self:
            return self._ai_serialize_fields_data()
        if not front_end_info:
            return "{}"
        parsed = _parse_frontend_dict(front_end_info)
        if parsed is None:
            return turn.scrub_text(self.env, str(front_end_info))
        excluded = RELATIONAL_AI_TYPES + ("binary",)
        safe_vals = {
            k: v
            for k, v in parsed.items()
            if k in self._fields and self._fields[k].type not in excluded
        }
        return self.new(safe_vals)._ai_serialize_fields_data()

    def _ai_initialise_context(
        self, caller_component, text_selection=None, front_end_info=None
    ):
        turn, _ = get_or_create_turn(self.env)
        turn.ensure_session(self.env)
        context = []
        record_callers = ("html_field_record", "chatter_ai_button", "mail_composer")
        if caller_component in record_callers:
            serialized = self._serialize_draft_or_record(turn, front_end_info)
            context.append(
                SanitizedStr(
                    f"You were called within an Odoo {self._name} record. "
                    "Your answers should take the record's details into account. "
                    "The following JSON contains all of the record's details: "
                    f"{serialized}"
                )
            )

        if caller_component == "html_field_text_select":
            scrubbed_sel = turn.scrub_text(self.env, text_selection or "")
            context.append(
                SanitizedStr(
                    "The text that you will be rewritting is the following: "
                    f"{scrubbed_sel}"
                )
            )
        else:
            context.append(
                SanitizedStr(
                    "ALWAYS FORMAT YOUR ANSWERS USING MARKDOWN, AVOID USING HTML. "
                    "Don't use unecessary formatting like code blocks if not needed."
                )
            )
        return context

    def _ai_read_scalars(self, scalar_fnames, key):
        engine = self.env["ai.privacy.engine"]
        if not any(_is_virtual(r) for r in self):
            return engine.sanitize_records(
                self,
                field_names=scalar_fnames,
                session_key=key,
                context_source=CONTEXT_SOURCE,
            )["records"]
        return [
            engine._odoo_ai_sanitize_virtual_record(
                rec,
                field_names=scalar_fnames,
                session_key=key,
                context_source=CONTEXT_SOURCE,
            )["records"][0]
            for rec in self
        ]

    def _ai_read_put_relation(self, out_row, record, resolver, fname):
        field = self._fields[fname]
        if not self.env["ai.privacy.engine"]._can_read_field(record, field):
            return
        rule = resolver.rule(self._name, fname)
        if rule and rule.action == "block":
            return
        if rule and rule.action == "redact":
            out_row[fname] = REDACTED
            return
        co_records = record[fname]
        if not co_records:
            out_row[fname] = False
        elif field.type == "many2one_reference":
            ref_model = record[field.model_field]
            out_row[fname] = (
                {"model": ref_model, "ids": co_records} if ref_model else False
            )
        else:
            out_row[fname] = {"model": co_records._name, "ids": co_records._ids}

    def _is_binary_allowed(self, fname) -> bool:
        for r in self:
            rule = PolicyResolver(self.env, _record_company(r)).rule(self._name, fname)
            if not (rule and rule.action == "allow"):
                return False
        return True

    def _scrub_plain_files(self, files_dict, turn):
        for fmeta in files_dict.values():
            is_txt = isinstance(fmeta, dict) and fmeta.get("mimetype") == "text/plain"
            if is_txt and isinstance(fmeta.get("value"), str):
                fmeta["value"] = turn.scrub_text(self.env, fmeta["value"])

    def _ai_read_binaries(self, vals_list, bin_fnames, files_dict, turn):
        if not bin_fnames or files_dict is None:
            return files_dict
        allowed_bin = [f for f in bin_fnames if self._is_binary_allowed(f)]
        if not allowed_bin:
            return files_dict
        bin_vals, files_dict = super()._ai_read(allowed_bin, files_dict)
        bin_by_id = {v["id"]: v for v in bin_vals}
        for out_row in vals_list:
            src = bin_by_id.get(out_row["id"], {})
            for fname in allowed_bin:
                if fname in src:
                    out_row[fname] = src[fname]
        self._scrub_plain_files(files_dict, turn)
        return files_dict

    def _partition_ai_fields(self, fnames):
        scalars, rel, bins = [], [], []
        for f in fnames:
            if f == "id" or f not in self._fields:
                continue
            ttype = self._fields[f].type
            if ttype in RELATIONAL_AI_TYPES:
                rel.append(f)
            elif ttype in ("binary", "image"):
                bins.append(f)
            else:
                scalars.append(f)
        return scalars, rel, bins

    def _build_ai_read_row(self, record, row, rel_fnames):
        resolver = PolicyResolver(self.env, _record_company(record))
        out_row = {
            k: (SanitizedStr(v) if isinstance(v, str) else v)
            for k, v in row.items()
            if k != "id"
        }
        out_row["id"] = record.id
        for fname in rel_fnames:
            self._ai_read_put_relation(out_row, record, resolver, fname)
        return out_row

    def _ai_read(self, fnames, files_dict):
        if not self:
            return [], files_dict
        fnames = fnames or ["display_name"]
        is_pub = self._name in PUBLIC_LABEL_MODELS
        if is_pub and set(fnames) <= {"id", "display_name", "name"}:
            return super()._ai_read(fnames, files_dict)

        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)
        scalar_fnames, rel_fnames, bin_fnames = self._partition_ai_fields(fnames)
        sanitized_rows = self._ai_read_scalars(scalar_fnames, key)
        vals_list = [
            self._build_ai_read_row(rec, row, rel_fnames)
            for rec, row in zip(self, sanitized_rows, strict=True)
        ]
        files_dict = self._ai_read_binaries(vals_list, bin_fnames, files_dict, turn)
        return vals_list, files_dict

    def _get_ai_context(self, field_paths):
        self.ensure_one()
        turn, _ = get_or_create_turn(self.env)
        turn.ensure_session(self.env)
        resolver = PolicyResolver(self.env, _record_company(self))
        safe_paths = [
            pruned
            for p in (field_paths or ())
            if (pruned := _prune_field_path(self.env, resolver, self._name, p))
        ]
        snapshot_json, files = super()._get_ai_context(safe_paths)
        return SanitizedStr(snapshot_json), files

    def _ai_format_records(self):
        if not self or self._name in PUBLIC_LABEL_MODELS:
            return super()._ai_format_records()
        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)
        res = self.env["ai.privacy.engine"].sanitize_records(
            self,
            field_names=["display_name"],
            session_key=key,
            context_source=CONTEXT_SOURCE,
        )
        return {
            row["id"]: SanitizedStr(row.get("display_name") or "")
            for row in res["records"]
        }

    def _fill_ai_field(self, field, field_prompt=None):
        with privacy_turn(self.env):
            return super()._fill_ai_field(field, field_prompt=field_prompt)

    def _fill_ai_property(self, fname, property_definition):
        with privacy_turn(self.env):
            return super()._fill_ai_property(fname, property_definition)

    def get_ai_field_value(self, fname, changes):
        with privacy_turn(self.env):
            return super().get_ai_field_value(fname, changes)

    def get_ai_property_value(self, full_name, changes):
        with privacy_turn(self.env):
            return super().get_ai_property_value(full_name, changes)

    @api.model
    def ai_find_default_records(self, comodel, domain, field_name, property_name=None):
        records = super().ai_find_default_records(
            comodel, domain, field_name, property_name=property_name
        )
        if records and comodel not in PUBLIC_LABEL_MODELS:
            turn, _ = get_or_create_turn(self.env)
            key = turn.ensure_session(self.env)
            if PolicyResolver(self.env, self.env.company).is_sendable(comodel):
                self.env["ai.privacy.engine"].sanitize_records(
                    records,
                    field_names=["display_name"],
                    session_key=key,
                    context_source=CONTEXT_SOURCE,
                )
        return records
