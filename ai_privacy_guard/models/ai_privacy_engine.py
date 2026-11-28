# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import math
import re
import secrets

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

REDACTED = "[REDACTED]"
OUTBOUND_TOKEN_RE = re.compile(r"\[([A-Z][A-Z0-9_]*_\d+)\]")
MAGIC_LOG_FIELDS = frozenset({"create_uid", "write_uid", "create_date", "write_date"})
NUMERIC_TYPES = frozenset({"integer", "float", "monetary"})
TEXT_TYPES = frozenset({"char", "text", "html"})
RELATIONAL_TYPES = frozenset({"many2one", "one2many", "many2many"})
MAX_RELATED_DEPTH = 5
MIN_FREE_TEXT_LEN = 3


class AiPrivacyEngine(models.AbstractModel):
    _name = "ai.privacy.engine"
    _description = "AI Privacy Pseudonymization Engine"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @api.model
    def sanitize(
        self,
        model_name,
        res_ids,
        field_names=None,
        session_key=None,
        context_source="api",
    ):
        """RPC-friendly entry point that browses records and sanitizes them."""
        if model_name not in self.env:
            raise UserError(self.env._("Unknown model: %s", model_name))
        records = self.env[model_name].browse(res_ids)
        return self.sanitize_records(
            records,
            field_names=field_names,
            session_key=session_key,
            context_source=context_source,
        )

    @api.model
    def sanitize_records(
        self,
        records,
        field_names=None,
        session_key=None,
        context_source="api",
    ):
        """Sanitize an Odoo recordset according to active privacy policies.

        Returns a dict with ``session_key``, ``model``, ``records`` and ``masked``.
        """
        records = records.with_env(self.env)
        records.check_access("read")
        model_name = records._name
        session_model = self.env["ai.privacy.session"]

        if session_key:
            session_data = session_model._read_session(session_key)
        else:
            session_data = {
                "tokens": {},
                "index": {},
                "counters": {},
                "scale_factor": secrets.SystemRandom().uniform(0.5, 2.0),
            }

        policy_cache = {}
        rule_cache = {}
        resolved_fields = self._select_fields(
            records, field_names, policy_cache, rule_cache
        )
        root_policy = self._get_active_policy(model_name, policy_cache)

        in_call_redacted = set()
        sanitized_rows = []
        fields_masked = {}
        action_count = 0
        # Keep track of text-bearing keys per row for the second-pass free-text scan.
        unmasked_text_slots = []

        for record in records:
            row = {"id": record.id}
            for fname in resolved_fields:
                if fname == "id":
                    continue
                field = records._fields[fname]
                rule = self._resolve_rule(
                    model_name, fname, policy_cache, rule_cache
                )

                if rule and rule["action"] == "block":
                    self._collect_blocked_value(
                        record, fname, field, in_call_redacted
                    )
                    fields_masked[fname] = "block"
                    action_count += 1
                    continue

                if field.type in RELATIONAL_TYPES:
                    value, rel_action = self._sanitize_relational(
                        record,
                        fname,
                        field,
                        rule,
                        session_data,
                        policy_cache,
                        rule_cache,
                        in_call_redacted,
                    )
                    row[fname] = value
                    if rel_action:
                        fields_masked[fname] = rel_action
                        action_count += 1
                    continue

                if rule and rule["action"] != "allow":
                    val, applied = self._apply_scalar_rule(
                        record,
                        fname,
                        field,
                        rule,
                        session_data,
                        in_call_redacted,
                    )
                    row[fname] = val
                    if applied:
                        fields_masked[fname] = rule["action"]
                        action_count += 1
                else:
                    raw_val = self._convert_scalar(record[fname], field)
                    row[fname] = raw_val
                    if field.type in TEXT_TYPES and isinstance(raw_val, str) and raw_val:
                        unmasked_text_slots.append((row, fname))

            sanitized_rows.append(row)

        # Second pass: always neutralize outbound injected tokens in unmasked text,
        # and optionally scrub known sensitive values when apply_on_free_text is enabled.
        apply_free_text = bool(root_policy and root_policy["apply_on_free_text"])
        replacements = (
            self._build_free_text_replacements(session_data, in_call_redacted)
            if apply_free_text
            else []
        )
        for row, fname in unmasked_text_slots:
            row[fname] = self._scrub_text(row[fname], replacements)

        if session_key:
            session_model._write_session(session_key, session_data)
        else:
            session_key = session_model._create_session(session_data)

        self.env["ai.privacy.audit"]._log_event(
            operation="sanitize",
            model_name=model_name,
            res_count=len(records),
            fields_masked=fields_masked,
            action_count=action_count,
            context_source=context_source,
            session_key=session_key,
        )

        return {
            "session_key": session_key,
            "model": model_name,
            "records": sanitized_rows,
            "masked": fields_masked,
        }

    @api.model
    def sanitize_text(self, text, session_key):
        """Scrub outbound text using known pseudonymized values in the session."""
        session_data = self.env["ai.privacy.session"]._read_session(session_key)
        if not text or not isinstance(text, str):
            return text
        replacements = self._build_free_text_replacements(session_data, set())
        return self._scrub_text(text, replacements)

    @api.model
    def restore_response(self, text, session_key, context_source="api"):
        """Restore reversible session tokens in LLM output when access allows it."""
        session_data = self.env["ai.privacy.session"]._read_session(session_key)
        if not text or not isinstance(text, str):
            return text

        tokens = session_data.get("tokens") or {}
        if not tokens:
            return text

        prefixes = sorted(
            {tok.rsplit("_", 1)[0] for tok in tokens if "_" in tok},
            key=len,
            reverse=True,
        )
        if not prefixes:
            return text

        pattern = re.compile(
            r"\[\s*(" + "|".join(re.escape(p) for p in prefixes) + r")[ _-]?0*(\d+)\s*\]",
            re.IGNORECASE,
        )

        restored_count = 0
        models_touched = set()
        res_ids_touched = set()

        def _replace(match):
            nonlocal restored_count
            norm_token = f"{match.group(1).upper()}_{int(match.group(2)):02d}"
            entry = tokens.get(norm_token)
            if not entry:
                return match.group(0)
            if not self._user_can_read_entry(entry):
                return match.group(0)
            restored_count += 1
            models_touched.add(entry["model"])
            res_ids_touched.add((entry["model"], entry["res_id"]))
            return str(entry["value"])

        restored_text = pattern.sub(_replace, text)

        self.env["ai.privacy.audit"]._log_event(
            operation="restore",
            model_name=", ".join(sorted(models_touched)) if models_touched else False,
            res_count=len(res_ids_touched),
            fields_masked={},
            action_count=restored_count,
            context_source=context_source,
            session_key=session_key,
        )
        return restored_text

    @api.model
    def _cron_gc(self):
        self.env["ai.privacy.session"]._gc_expired()
        self.env["ai.privacy.audit"]._gc_old()
        return True

    # ------------------------------------------------------------------
    # Policy and Rule Resolution
    # ------------------------------------------------------------------

    @api.model
    def _get_active_policy(self, model_name, policy_cache):
        if model_name in policy_cache:
            return policy_cache[model_name]

        policy_obj = self.env["ai.privacy.policy"].sudo()
        company_id = self.env.company.id
        policies = policy_obj.search(
            [
                ("model", "=", model_name),
                ("active", "=", True),
                ("company_id", "in", [company_id, False]),
            ]
        )
        # Prefer company-specific policy over global (company_id=False) policy.
        selected = policies.filtered(lambda p: p.company_id.id == company_id)[:1]
        if not selected:
            selected = policies.filtered(lambda p: not p.company_id)[:1]

        if not selected:
            policy_cache[model_name] = None
            return None

        rules_by_field = {}
        for rule in selected.rule_ids:
            rules_by_field[rule.field_name] = {
                "action": rule.action,
                "prefix": rule.token_prefix or "TOKEN",
                "bucket_size": rule.bucket_size or 1000.0,
            }

        policy_data = {
            "id": selected.id,
            "mode": selected.mode,
            "apply_on_free_text": selected.apply_on_free_text,
            "rules": rules_by_field,
        }
        policy_cache[model_name] = policy_data
        return policy_data

    @api.model
    def _resolve_rule(
        self, model_name, fname, policy_cache, rule_cache, depth=0
    ):
        cache_key = (model_name, fname)
        if cache_key in rule_cache:
            return rule_cache[cache_key]

        policy = self._get_active_policy(model_name, policy_cache)
        if policy and fname in policy["rules"]:
            rule = policy["rules"][fname]
            rule_cache[cache_key] = rule
            return rule

        if depth < MAX_RELATED_DEPTH and model_name in self.env:
            field = self.env[model_name]._fields.get(fname)
            if field and field.related:
                target = self._walk_related_field(model_name, field.related)
                if target:
                    target_model, target_fname = target
                    related_rule = self._resolve_rule(
                        target_model,
                        target_fname,
                        policy_cache,
                        rule_cache,
                        depth=depth + 1,
                    )
                    if related_rule is not None:
                        rule_cache[cache_key] = related_rule
                        return related_rule

        if policy and policy["mode"] == "allowlist":
            block_rule = {"action": "block", "prefix": None, "bucket_size": 0.0}
            rule_cache[cache_key] = block_rule
            return block_rule

        rule_cache[cache_key] = None
        return None

    @api.model
    def _walk_related_field(self, model_name, related_path):
        parts = related_path.split(".")
        cur_model = model_name
        for seg in parts[:-1]:
            if cur_model not in self.env:
                return None
            rel_field = self.env[cur_model]._fields.get(seg)
            if not rel_field or not rel_field.comodel_name:
                return None
            cur_model = rel_field.comodel_name
        if cur_model not in self.env:
            return None
        last_fname = parts[-1]
        if last_fname not in self.env[cur_model]._fields:
            return None
        return (cur_model, last_fname)

    @api.model
    def _select_fields(self, records, field_names, policy_cache, rule_cache):
        model_fields = records._fields
        if field_names is None:
            candidates = list(model_fields.keys())
        else:
            candidates = [f for f in field_names if f in model_fields]

        selected = []
        for fname in candidates:
            field = model_fields[fname]
            if field.groups and not self.env.user.has_groups(field.groups):
                continue
            if field_names is None:
                if fname in MAGIC_LOG_FIELDS:
                    continue
                if fname.startswith(("message_", "activity_")):
                    continue
            if field.type == "binary":
                rule = self._resolve_rule(
                    records._name, fname, policy_cache, rule_cache
                )
                if not rule or rule["action"] != "allow":
                    continue
            selected.append(fname)
        return selected

    # ------------------------------------------------------------------
    # Value Conversion and Masking Actions
    # ------------------------------------------------------------------

    @api.model
    def _convert_scalar(self, raw_value, field):
        if field.type == "html":
            return html2plaintext(raw_value).strip() if raw_value else False
        if field.type in ("char", "text", "selection"):
            return str(raw_value) if raw_value else False
        if field.type == "date":
            return fields.Date.to_string(raw_value) if raw_value else False
        if field.type == "datetime":
            return fields.Datetime.to_string(raw_value) if raw_value else False
        if field.type == "boolean":
            return bool(raw_value)
        if field.type in NUMERIC_TYPES:
            return raw_value if raw_value is not False and raw_value is not None else False
        return raw_value

    @api.model
    def _is_empty_value(self, value, field):
        if field.type in NUMERIC_TYPES:
            return value is False or value is None
        if field.type == "boolean":
            return False
        return not value

    @api.model
    def _apply_scalar_rule(
        self, record, fname, field, rule, session_data, in_call_redacted
    ):
        action = rule["action"]
        raw_value = record[fname]
        if self._is_empty_value(raw_value, field):
            return self._convert_scalar(raw_value, field), False

        converted = self._convert_scalar(raw_value, field)
        if action == "redact":
            if isinstance(converted, str) and len(converted) >= MIN_FREE_TEXT_LEN:
                in_call_redacted.add(converted)
            return REDACTED, True

        if action == "pseudonymize":
            token = self._issue_token(
                session_data=session_data,
                prefix=rule["prefix"],
                model_name=record._name,
                res_id=record.id,
                field_name=fname,
                real_value=str(converted),
            )
            return token, True

        if action == "scale":
            factor = session_data["scale_factor"]
            if field.type == "integer":
                return int(round(raw_value * factor)), True
            return round(float(raw_value) * factor, 2), True

        if action == "generalize":
            if field.type in ("date", "datetime"):
                return converted[:7], True
            bucket = rule["bucket_size"] or 1000.0
            low = math.floor(float(raw_value) / bucket) * bucket
            high = low + bucket
            return f"{low:g}-{high:g}", True

        return converted, False

    @api.model
    def _sanitize_relational(
        self,
        record,
        fname,
        field,
        explicit_rule,
        session_data,
        policy_cache,
        rule_cache,
        in_call_redacted,
    ):
        rel_records = record[fname]
        if not rel_records:
            return (False if field.type == "many2one" else []), False

        comodel = field.comodel_name
        eff_rule = explicit_rule
        from_comodel = False
        if not eff_rule:
            eff_rule = self._resolve_rule(
                comodel, "display_name", policy_cache, rule_cache
            )
            if (
                (not eff_rule or eff_rule["action"] == "allow")
                and comodel in self.env
                and "name" in self.env[comodel]._fields
            ):
                eff_rule = self._resolve_rule(
                    comodel, "name", policy_cache, rule_cache
                )
            from_comodel = True

        action = eff_rule["action"] if eff_rule else "allow"
        items = []
        applied = False

        for rel in rel_records:
            disp = rel.display_name or ""
            if action == "allow":
                items.append({"id": rel.id, "display_name": disp})
            elif action == "block" and from_comodel:
                if disp and len(disp) >= MIN_FREE_TEXT_LEN:
                    in_call_redacted.add(disp)
                items.append({"id": rel.id})
                applied = True
            elif action == "redact":
                if disp and len(disp) >= MIN_FREE_TEXT_LEN:
                    in_call_redacted.add(disp)
                items.append({"id": rel.id, "display_name": REDACTED})
                applied = True
            elif action == "pseudonymize":
                if disp:
                    token = self._issue_token(
                        session_data=session_data,
                        prefix=eff_rule["prefix"],
                        model_name=comodel,
                        res_id=rel.id,
                        field_name="display_name",
                        real_value=disp,
                    )
                    items.append({"id": rel.id, "display_name": token})
                    applied = True
                else:
                    items.append({"id": rel.id, "display_name": False})
            else:
                items.append({"id": rel.id, "display_name": disp})

        result = items[0] if field.type == "many2one" else items
        return result, (action if applied else False)

    @api.model
    def _collect_blocked_value(self, record, fname, field, in_call_redacted):
        raw_value = record[fname]
        if field.type in RELATIONAL_TYPES:
            for rel in raw_value:
                if rel.display_name and len(rel.display_name) >= MIN_FREE_TEXT_LEN:
                    in_call_redacted.add(rel.display_name)
            return
        if self._is_empty_value(raw_value, field):
            return
        converted = self._convert_scalar(raw_value, field)
        if isinstance(converted, str) and len(converted) >= MIN_FREE_TEXT_LEN:
            in_call_redacted.add(converted)

    # ------------------------------------------------------------------
    # Token Management, Free-Text Scrubbing, and Access Checks
    # ------------------------------------------------------------------

    @api.model
    def _issue_token(
        self,
        *,
        session_data,
        prefix,
        model_name,
        res_id,
        field_name,
        real_value,
    ):
        index_key = f"{prefix}|{real_value}"
        existing_id = session_data["index"].get(index_key)
        if existing_id:
            return f"[{existing_id}]"

        counter = session_data["counters"].get(prefix, 0) + 1
        session_data["counters"][prefix] = counter
        token_id = f"{prefix}_{counter:02d}"
        session_data["index"][index_key] = token_id
        session_data["tokens"][token_id] = {
            "model": model_name,
            "res_id": res_id,
            "field": field_name,
            "value": real_value,
        }
        return f"[{token_id}]"

    @api.model
    def _build_free_text_replacements(self, session_data, in_call_redacted):
        mapping = {}
        for tok_id, entry in (session_data.get("tokens") or {}).items():
            val = entry.get("value")
            if isinstance(val, str) and len(val) >= MIN_FREE_TEXT_LEN:
                mapping.setdefault(val.casefold(), f"[{tok_id}]")
        for secret_val in in_call_redacted:
            if isinstance(secret_val, str) and len(secret_val) >= MIN_FREE_TEXT_LEN:
                mapping.setdefault(secret_val.casefold(), REDACTED)

        # Preserve original-case keys for regex matching, sorted longest first.
        originals = {}
        for entry in (session_data.get("tokens") or {}).values():
            val = entry.get("value")
            if isinstance(val, str) and len(val) >= MIN_FREE_TEXT_LEN:
                originals[val] = mapping[val.casefold()]
        for secret_val in in_call_redacted:
            if isinstance(secret_val, str) and len(secret_val) >= MIN_FREE_TEXT_LEN:
                originals.setdefault(secret_val, REDACTED)

        return sorted(originals.items(), key=lambda item: len(item[0]), reverse=True)

    @api.model
    def _scrub_text(self, text, replacements):
        # Neutralize any literal token-like patterns first to prevent injection.
        scrubbed = OUTBOUND_TOKEN_RE.sub(r"(\1)", text)
        if not replacements:
            return scrubbed

        lookup = {orig.casefold(): repl for orig, repl in replacements}
        pattern = re.compile(
            "|".join(re.escape(orig) for orig, _repl in replacements),
            re.IGNORECASE,
        )
        return pattern.sub(lambda m: lookup[m.group(0).casefold()], scrubbed)

    @api.model
    def _user_can_read_entry(self, entry):
        model_name = entry.get("model")
        res_id = entry.get("res_id")
        field_name = entry.get("field")
        if not model_name or not res_id or model_name not in self.env:
            return False

        record = self.env[model_name].browse(res_id)
        if not record.exists() or not record.has_access("read"):
            return False

        if field_name and field_name in record._fields:
            field = record._fields[field_name]
            if field.groups and not self.env.user.has_groups(field.groups):
                return False
        return True
