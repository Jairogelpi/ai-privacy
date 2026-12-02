# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json

from odoo import models
from odoo.api import NewId
from odoo.exceptions import AccessError

from odoo.addons.ai_privacy_guard.models.ai_privacy_engine import FORBIDDEN_MODELS
from odoo.addons.ai_privacy_guard.tools.policy_resolver import PolicyResolver
from odoo.addons.ai_privacy_guard.tools.sanitize_run import REDACTED

from ..tools.turn_session import SanitizedStr, get_or_create_turn
from .res_config_settings import PARAM_BLOCK_FILES

_REL_TYPES = frozenset(
    {"many2one", "one2many", "many2many", "reference", "many2one_reference"}
)


class BaseModelPrivacy(models.AbstractModel):
    _inherit = "base"

    def _ai_privacy_is_blocked_model(self) -> bool:
        if self._name in FORBIDDEN_MODELS:
            return True
        return not PolicyResolver(self.env, self.env.company).is_sendable(self._name)

    def _ai_serialize_fields_data(self):
        if self._name != "ir.attachment":
            try:
                self.env["ai.tool"]._check_agent_model_access(self._name)
            except ValueError:
                return f"Data of {self._name} records cannot be used by AI Agents"
        if self._ai_privacy_is_blocked_model():
            return f"Data of {self._name} records cannot be used by AI Agents"
        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)
        res = self.env["ai.privacy.engine"].sanitize_records(
            self,
            session_key=key,
            context_source=turn.context_source,
        )
        data = res["records"][0] if res["records"] else {}
        return SanitizedStr(json.dumps(data, default=str, ensure_ascii=False))

    def _ai_merge_sanitized_row(self, fnames, vals, s_row):
        merged = {"id": vals["id"]}
        for fname in fnames:
            field = self._fields.get(fname)
            if not field:
                continue
            if field.type in ("binary", "image"):
                if fname in vals:
                    merged[fname] = vals[fname]
            elif field.type in _REL_TYPES:
                if fname in s_row:
                    merged[fname] = vals.get(fname)
            elif fname in s_row:
                merged[fname] = s_row[fname]
        return merged

    def _ai_sanitize_vals_list(self, fnames, vals_list, turn, key):
        engine = self.env["ai.privacy.engine"]
        real_recs = self.filtered(lambda r: not isinstance(r.id, NewId))
        sanitized_by_id = {}
        if real_recs:
            res = engine.sanitize_records(
                real_recs,
                field_names=fnames,
                session_key=key,
                context_source=turn.context_source,
            )
            sanitized_by_id = {row["id"]: row for row in res["records"]}
        for rec in self - real_recs:
            v_res = engine._odoo_ai_sanitize_virtual_record(
                rec, fnames, key, turn.context_source
            )
            if v_res["records"]:
                sanitized_by_id[rec.id] = v_res["records"][0]

        out = []
        for idx, vals in enumerate(vals_list):
            s_row = sanitized_by_id.get(vals.get("id"))
            if s_row is None and idx < len(self):
                s_row = sanitized_by_id.get(self[idx].id)
            if s_row is not None:
                out.append(self._ai_merge_sanitized_row(fnames, vals, s_row))
        return out

    def _ai_read(self, fnames=None, files_parts=None, files_checksums=None):
        if self._ai_privacy_is_blocked_model():
            raise AccessError(
                self.env._(
                    "Records of model %s cannot be sent to an AI provider.",
                    self._name,
                )
            )
        fnames = list(fnames) if fnames else ["display_name"]
        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)

        start_parts = len(files_parts or ())
        vals_list, out_parts, out_checksums = super()._ai_read(
            fnames=fnames,
            files_parts=files_parts,
            files_checksums=files_checksums,
        )
        new_parts = out_parts[start_parts:]
        block_files = self.env["ir.config_parameter"].sudo().get_bool(
            PARAM_BLOCK_FILES, True
        )
        if block_files:
            kept_parts = [
                p for p in new_parts if isinstance(p, dict) and p.get("type") == "text"
            ]
            out_parts = list(out_parts[:start_parts]) + kept_parts
            new_parts = kept_parts
        text_parts = [
            p
            for p in new_parts
            if isinstance(p, dict)
            and p.get("type") == "text"
            and isinstance(p.get("text"), str)
            and p["text"]
        ]
        if text_parts:
            scrubbed = turn.scrub_texts(self.env, [p["text"] for p in text_parts])
            for part, val in zip(text_parts, scrubbed, strict=True):
                part["text"] = str(val)

        sanitized_vals = self._ai_sanitize_vals_list(fnames, vals_list, turn, key)
        return sanitized_vals, out_parts, out_checksums

    def _ai_format_records(self):
        if not self:
            return {}
        if self._ai_privacy_is_blocked_model():
            return {r.id: REDACTED for r in self}
        turn, _ = get_or_create_turn(self.env)
        key = turn.ensure_session(self.env)
        res = self.env["ai.privacy.engine"].sanitize_records(
            self,
            field_names=["display_name"],
            session_key=key,
            context_source=turn.context_source,
        )
        return {
            row["id"]: row.get("display_name", REDACTED)
            for row in res["records"]
        }
