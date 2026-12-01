# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import api, models

from odoo.addons.ai_privacy_guard.tools.field_types import (
    DATE_TYPES,
    NUMERIC_TYPES,
    RELATIONAL_TYPES,
    TEXT_TYPES,
)
from odoo.addons.ai_privacy_guard.tools.sanitize_run import REDACTED, SanitizeRun
from odoo.addons.ai_privacy_guard.tools.text_scrubber import TextSettings
from odoo.addons.ai_privacy_guard.tools.token_vault import TokenVault
from odoo.addons.ai_privacy_guard.tools.values import (
    bucket_label,
    convert_scalar,
    is_empty,
)


def _virtual_token_meta(record, origin, fname, val):
    field = record._fields[fname]
    same_as_origin = bool(
        origin and val == convert_scalar(origin.sudo()[fname], field)
    )
    sources = [(origin._name, origin.id, fname)] if same_as_origin else []
    is_rec_label = fname in (record._rec_name, "display_name")
    identity = (
        f"{origin._name},{origin.id}"
        if (origin and is_rec_label and same_as_origin)
        else f"={val}"
    )
    return sources, identity


class AiPrivacyEngine(models.AbstractModel):
    _inherit = "ai.privacy.engine"

    _odoo_ai_bridge_enabled = True

    @api.model
    def _odoo_ai_seed_actor(self, session_key, context_source="odoo_ai"):
        """Register the current user and their partner in ``session_key``."""
        if self.env.user._is_public():
            return
        sessions = self.env["ai.privacy.session"]
        data = sessions._read_session(session_key)
        run = SanitizeRun(self.env, TokenVault(data))
        changed = False
        for rec in (self.env.user, self.env.user.partner_id):
            if rec and run.resolver(rec).policy(rec._name):
                self._register_known_values(rec, run)
                changed = True
        if changed:
            sessions._write_session(session_key, run.vault.to_dict())

    @api.model
    def _odoo_ai_sanitize_texts_batch(
        self, texts, session_key, context_source="odoo_ai"
    ):
        """Scrub a list of outbound texts in a single engine + NER pass."""
        if not texts:
            return []
        sessions = self.env["ai.privacy.session"]
        data = sessions._read_session(session_key)
        run = SanitizeRun(self.env, TokenVault(data))
        holder = {}
        for idx, text in enumerate(texts):
            if text and isinstance(text, str):
                run.put_text(holder, idx, text, TextSettings(extended=True))
            else:
                holder[idx] = text
        self._scrub_texts(run)
        sessions._write_session(session_key, run.vault.to_dict())
        if run.action_count:
            self.env["ai.privacy.audit"]._log_event(
                operation="sanitize",
                model_name=False,
                res_count=0,
                fields_masked={},
                action_count=run.action_count,
                context_source=context_source,
                session_key=session_key,
            )
        return [holder[idx] for idx in range(len(texts))]

    @api.model
    def _seed_virtual_known_values(self, record, origin, run):
        if origin:
            self._register_known_values(origin, run)
            for linked in self._linked_records(origin, run):
                self._register_known_values(linked, run)
        policy = run.resolver(record).policy(record._name)
        for fname, rule in (policy.rules if policy else {}).items():
            field = record._fields.get(fname)
            if field is None or field.type not in TEXT_TYPES or not rule.protects:
                continue
            val = convert_scalar(record.sudo()[fname], field)
            if not val:
                continue
            if rule.action == "pseudonymize":
                sources, identity = _virtual_token_meta(record, origin, fname, val)
                run.vault.issue(
                    rule.prefix,
                    str(val),
                    identity=identity,
                    sources=sources,
                    is_name=fname == record._rec_name,
                )
            else:
                run.vault.remember_redacted(val, is_name=fname == record._rec_name)

    @api.model
    def _mask_virtual_scalar(self, record, origin, name, rule, run):
        field = record._fields[name]
        val = convert_scalar(record[name], field)
        if rule.action == "pseudonymize":
            sources, identity = _virtual_token_meta(record, origin, name, val)
            return run.vault.issue(
                rule.prefix,
                str(val),
                identity=identity,
                sources=sources,
                is_name=name == record._rec_name,
            )[1]
        if rule.action == "scale" and field.type in NUMERIC_TYPES:
            scaled = val * run.vault.scale_factor
            return round(scaled) if field.type == "integer" else round(scaled, 2)
        if rule.action == "generalize" and field.type in DATE_TYPES:
            return val[:7]
        if rule.action == "generalize" and field.type in NUMERIC_TYPES:
            return bucket_label(val, rule.bucket_size)
        if field.type in TEXT_TYPES:
            run.vault.remember_redacted(val)
        return REDACTED

    @api.model
    def _put_virtual_relation(self, row, record, name, rule, run):
        co_recs = record[name]
        real_co = co_recs._origin if co_recs else co_recs
        items, action = self._sanitize_relation(real_co, rule, run)
        is_m2o = record._fields[name].type == "many2one"
        row[name] = (items[0] if items else False) if is_m2o else items
        if action:
            run.mark(name, action)

    @api.model
    def _put_virtual_unprotected(self, row, record, name, field, run):
        if field.type in TEXT_TYPES:
            run.put_text(row, name, convert_scalar(record[name], field))
        elif field.type in ("reference", "json", "properties"):
            self._put_structured(row, name, record[name], run)
        else:
            row[name] = convert_scalar(record[name], field)

    @api.model
    def _put_virtual_field(self, row, record, origin, name, run):
        field = record._fields[name]
        rule = run.resolver(record).rule(record._name, name)
        if field.type == "binary" and (not rule or rule.protects):
            return
        if rule and rule.action == "block":
            self._remember_blocked(record, name, rule, run)
            run.mark(name, "block")
        elif field.type in RELATIONAL_TYPES:
            self._put_virtual_relation(row, record, name, rule, run)
        elif rule and rule.protects and not is_empty(record[name], field):
            row[name] = self._mask_virtual_scalar(record, origin, name, rule, run)
            run.mark(name, rule.action)
        else:
            self._put_virtual_unprotected(row, record, name, field, run)

    @api.model
    def _odoo_ai_sanitize_virtual_record(
        self, record, field_names=None, session_key=None, context_source="odoo_ai"
    ):
        """Sanitize an unsaved ``NewId`` record (e.g. ``ai_fields`` draft edits)."""
        record = record.with_env(self.env)
        record.check_access("read")
        sessions = self.env["ai.privacy.session"]
        data = sessions._read_session(session_key) if session_key else None
        run = SanitizeRun(self.env, TokenVault(data))
        self._check_sendable(record, run)
        names = self._select_fields(record, field_names)

        origin = record._origin
        run.start_record(origin or record)
        if run.settings.scan:
            self._seed_virtual_known_values(record, origin, run)

        row = {"id": origin.id if origin else str(record.id)}
        for name in names:
            self._put_virtual_field(row, record, origin, name, run)

        self._scrub_texts(run)
        if session_key:
            sessions._write_session(session_key, run.vault.to_dict())
        else:
            session_key = sessions._create_session(run.vault.to_dict())

        self.env["ai.privacy.audit"]._log_event(
            operation="sanitize",
            model_name=record._name,
            res_count=1,
            fields_masked=run.masked,
            action_count=run.action_count,
            context_source=context_source,
            session_key=session_key,
        )
        return {
            "session_key": session_key,
            "model": record._name,
            "records": [row],
            "masked": run.masked,
        }
