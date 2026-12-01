# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from collections import defaultdict
from collections.abc import Mapping

from odoo import api, models
from odoo.exceptions import AccessError, UserError

from ..tools.context_entities import detect_in_context
from ..tools.entities import detect_identifiers, detect_names, name_candidates
from ..tools.field_types import (
    DATE_TYPES,
    NUMERIC_TYPES,
    RELATIONAL_TYPES,
    TEXT_TYPES,
)
from ..tools.sanitize_run import REDACTED, SanitizeRun
from ..tools.text_scrubber import TextSettings
from ..tools.token_vault import TokenVault
from ..tools.values import bucket_label, convert_scalar, is_empty

MAGIC_LOG_FIELDS = frozenset({"create_uid", "write_uid", "create_date", "write_date"})
TECHNICAL_PREFIXES = ("message_", "activity_")
# Models made of credentials, which no policy can make safe to send.
FORBIDDEN_MODELS = frozenset(
    {
        "ai.privacy.llm.model",
        "ai.privacy.session",
        "ir.access",
        "ir.config_parameter",
        "ir.mail_server",
        "oauth.authorization.code",
        "oauth.client",
        "res.users.apikeys",
    }
)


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
        self._check_arguments(res_ids, field_names)
        return self.sanitize_records(
            self.env[model_name].browse(res_ids),
            field_names=field_names,
            session_key=session_key,
            context_source=context_source,
        )

    @api.private
    @api.model
    def sanitize_records(
        self,
        records,
        field_names=None,
        session_key=None,
        context_source="api",
    ):
        """Sanitize an Odoo recordset according to active privacy policies.

        Return a dict with ``session_key``, ``model``, ``records`` and ``masked``.
        """
        records = records.with_env(self.env)
        records.check_access("read")
        sessions = self.env["ai.privacy.session"]
        data = sessions._read_session(session_key) if session_key else None
        run = SanitizeRun(self.env, TokenVault(data))
        self._check_sendable(records, run)
        names = self._select_fields(records, field_names)
        rows = []
        for record in records:
            run.start_record(record)
            if run.settings.scan:
                self._register_known_values(record, run)
                for linked in self._linked_records(record, run):
                    self._register_known_values(linked, run)
            rows.append(self._sanitize_record(record, names, run))
        # Only now is every sensitive value of the batch known.
        self._scrub_texts(run)

        if session_key:
            sessions._write_session(session_key, run.vault.to_dict())
        else:
            session_key = sessions._create_session(run.vault.to_dict())

        self.env["ai.privacy.audit"]._log_event(
            operation="sanitize",
            model_name=records._name,
            res_count=len(records),
            fields_masked=run.masked,
            action_count=run.action_count,
            context_source=context_source,
            session_key=session_key,
        )
        return {
            "session_key": session_key,
            "model": records._name,
            "records": rows,
            "masked": run.masked,
        }

    @api.model
    def sanitize_text(self, text, session_key, context_source="api"):
        """Scrub outbound text using the sensitive values of the session."""
        sessions = self.env["ai.privacy.session"]
        data = sessions._read_session(session_key)
        if not text or not isinstance(text, str):
            return text
        run = SanitizeRun(self.env, TokenVault(data))
        result = {}
        run.put_text(result, "text", text, TextSettings(extended=True))
        self._scrub_texts(run)
        sessions._write_session(session_key, run.vault.to_dict())
        self.env["ai.privacy.audit"]._log_event(
            operation="sanitize",
            model_name=False,
            res_count=0,
            fields_masked={},
            action_count=run.action_count,
            context_source=context_source,
            session_key=session_key,
        )
        return result["text"]

    @api.model
    def restore_response(self, text, session_key, context_source="api"):
        """Restore reversible session tokens in LLM output when access allows it."""
        data = self.env["ai.privacy.session"]._read_session(session_key)
        if not text or not isinstance(text, str):
            return text
        vault = TokenVault(data)
        readable = self._readable_sources(vault.sources_in(text))
        restored_text, restored = vault.restore(
            text,
            # Values without source were typed by the owner of the session.
            lambda sources: not sources or any(tuple(s) in readable for s in sources),
        )
        origins = {tuple(source[:2]) for sources in restored for source in sources}
        self.env["ai.privacy.audit"]._log_event(
            operation="restore",
            model_name=", ".join(sorted({model for model, _res_id in origins})),
            res_count=len(origins),
            fields_masked={},
            action_count=len(restored),
            context_source=context_source,
            session_key=session_key,
        )
        return restored_text

    # ------------------------------------------------------------------
    # Field selection and access
    # ------------------------------------------------------------------

    @api.model
    def _check_arguments(self, res_ids, field_names):
        """Check what comes from RPC, to fail clearly rather than send less."""
        if not isinstance(res_ids, list | tuple) or not all(
            type(res_id) is int for res_id in res_ids
        ):
            raise UserError(self.env._("Record IDs must be a list of integers."))
        if field_names is not None and (
            not isinstance(field_names, list | tuple)
            or not all(isinstance(name, str) for name in field_names)
        ):
            raise UserError(self.env._("Field names must be a list of strings."))

    @api.model
    def _check_sendable(self, records, run):
        if records._name in FORBIDDEN_MODELS:
            raise AccessError(
                self.env._("Records of model %s cannot be sent.", records._name)
            )
        for record in records:
            if not run.resolver(record).is_sendable(records._name):
                raise AccessError(
                    self.env._(
                        "Records of model %s cannot be sent without an AI privacy "
                        "policy.",
                        records._name,
                    )
                )

    @api.model
    def _can_read_field(self, records, field):
        # On purpose not bypassed in superuser mode: what leaves the database
        # depends on the groups of the user on whose behalf it is sent.
        if field.groups and not self.env.user.has_groups(field.groups):
            return False
        if (
            field.type in ("one2many", "many2many")
            and field.comodel_name in self.env
            and not self.env[field.comodel_name].sudo(False).has_access("read")
        ):
            return False
        return records.sudo(False)._has_field_access(field, "read")

    @api.model
    def _select_fields(self, records, field_names):
        if field_names is None:
            candidates = [
                name
                for name in records._fields
                if name not in MAGIC_LOG_FIELDS
                and not name.startswith(TECHNICAL_PREFIXES)
            ]
        else:
            unknown = [name for name in field_names if name not in records._fields]
            if unknown:
                raise UserError(
                    self.env._(
                        "Unknown fields of model %(model)s: %(fields)s",
                        model=records._name,
                        fields=", ".join(unknown),
                    )
                )
            candidates = field_names
        return [
            name
            for name in candidates
            if name != "id" and self._can_read_field(records, records._fields[name])
        ]

    @api.model
    def _readable_sources(self, sources):
        """Return which ``(model, res_id, field)`` the user can read."""
        ids_by_model = defaultdict(set)
        for model_name, res_id, _field_name in sources:
            if model_name in self.env:
                ids_by_model[model_name].add(res_id)
        readable = {}
        for model_name, ids in ids_by_model.items():
            records = self.env[model_name].browse(ids).exists()
            readable[model_name] = records._filtered_access("read")
        return {
            (model_name, res_id, field_name)
            for model_name, res_id, field_name in sources
            if model_name in readable
            and self._is_source_readable(readable[model_name], res_id, field_name)
        }

    @api.model
    def _is_source_readable(self, readable, res_id, field_name):
        record = readable.browse(res_id)
        if record not in readable:
            return False
        if field_name is None:
            return True
        field = record._fields.get(field_name)
        return field is not None and self._can_read_field(record, field)

    # ------------------------------------------------------------------
    # Known values
    # ------------------------------------------------------------------

    @api.model
    def _linked_records(self, record, run):
        """Yield the records whose data is commonly copied into ``record``.

        E.g. the customer of an order, named in its notes; the contact of a
        lead, which duplicates the address; or any protected relation, such as
        the bank accounts of a contact.
        """
        policy = run.resolver(record).policy(record._name)
        rules = policy.rules if policy else {}
        for name, field in record._fields.items():
            if field.type not in RELATIONAL_TYPES or name in MAGIC_LOG_FIELDS:
                continue
            is_protected = name in rules and rules[name].protects
            if is_protected or (field.type == "many2one" and field.store):
                yield from record.sudo()[name]

    @api.model
    def _register_known_values(self, record, run, field_names=None):
        """Register the protected text of a record, even if not requested.

        Otherwise asking only for a comment would send the names in it.
        """
        policy = run.resolver(record).policy(record._name)
        for name, rule in (policy.rules if policy else {}).items():
            if field_names is not None and name not in field_names:
                continue
            field = record._fields.get(name)
            if field is None or field.type not in TEXT_TYPES or not rule.protects:
                continue
            # A value must be scrubbed no matter who can read its field.
            for value in self._all_translations(record.sudo(), field):
                if rule.action == "pseudonymize":
                    self._issue_token(record, name, value, rule, run)
                else:
                    run.vault.remember_redacted(value, is_name=name == record._rec_name)

    @api.model
    def _all_translations(self, record, field):
        """Return the values of a text field, the one in the user language first.

        Notes are not necessarily written in the language of the user.
        """
        values = [record[field.name]]
        if field.translate:
            values += [
                record.with_context(lang=lang)[field.name]
                for lang, _name in self.env["res.lang"].get_installed()
            ]
        converted = (convert_scalar(value, field) for value in values)
        return list(dict.fromkeys(filter(None, converted)))

    @api.model
    def _register_mentioned_partners(self, run):
        """Register the contacts named in texts, related to them or not.

        The outcome tells whether a text matches the data of a contact, so that
        data is only compared if the user can read it. Of other contacts,
        employees only get their name hidden, and external users nothing.
        """
        names = set()
        for container, key, settings in run.text_slots:
            if settings.scan and settings.extended:
                names |= name_candidates(container[key])
        if not names:
            return
        partners = self.env["res.partner"].sudo().with_context(active_test=False)
        partners = partners._ai_privacy_search_names(names)
        readable = partners.with_env(self.env)._filtered_access("read")
        for partner in partners:
            if partner in readable:
                self._register_known_values(partner, run)
            elif self.env.user._is_internal():
                self._register_known_values(partner, run, ["name"])

    @api.model
    def _register_terms(self, run):
        """Register the dictionary of nicknames and other sensitive terms."""
        for term in self.env["ai.privacy.term"]._get_terms(run.companies):
            partner = term.partner_id
            rule = partner and run.resolver(partner).label_rule("res.partner")
            if not rule or rule.action != "pseudonymize":
                run.vault.remember_redacted(term.name)
                continue
            name = partner.name or term.name
            self._issue_token(partner, "name", name, rule, run)
            self._issue_token(partner, "name", term.name, rule, run, is_name=False)

    @api.model
    def _token_identity(self, record, field_name, value):
        """Return what a token stands for.

        Whatever names a record stands for the record itself, so that homonyms
        are told apart. Any other value stands for itself.
        """
        record = record.sudo()
        if field_name == "display_name":
            field_name = record._rec_name or field_name
        # E.g. the name of a user is the name of its contact.
        while related := record._fields[field_name].related:
            *path, field_name = related.split(".")
            for relation in path:
                record = record[relation][:1]
        if record and field_name in (record._rec_name, "display_name"):
            return f"{record._name},{record.id}"
        return f"={value}"

    @api.model
    def _issue_token(self, record, field_name, value, rule, run, is_name=None):
        if is_name is None:
            # Labels may include the name of other records.
            is_name = field_name == record._rec_name
        token_id, token = run.vault.issue(
            rule.prefix,
            value,
            identity=self._token_identity(record, field_name, value),
            sources=[(record._name, record.id, field_name)],
            is_name=is_name,
        )
        run.add_context(record, token_id)
        return token

    # ------------------------------------------------------------------
    # Free text
    # ------------------------------------------------------------------

    @api.model
    def _detect_entities(self, text):
        """Yield the ``(start, end, kind)`` of unregistered personal data.

        The kind is the prefix of the tokens: capital letters, digits and
        underscores.
        """
        yield from detect_identifiers(text)
        yield from detect_in_context(text)
        yield from detect_names(text)

    @api.model
    def _detect_entities_batch(self, texts):
        """Return the list of entities of each text, in the same order.

        To be extended to plug in a model that is slow to call for each text.
        """
        return [list(self._detect_entities(text)) for text in texts]

    @api.model
    def _scrub_texts(self, run):
        run.add_session_context()
        self._register_mentioned_partners(run)
        self._register_terms(run)
        texts = run.extended_texts()
        entities = dict(zip(texts, self._detect_entities_batch(texts), strict=True))
        run.scrub(entities)

    # ------------------------------------------------------------------
    # Record sanitization
    # ------------------------------------------------------------------

    @api.model
    def _sanitize_record(self, record, field_names, run):
        row = {"id": record.id}
        for name in field_names:
            field = record._fields[name]
            rule = run.resolver(record).rule(record._name, name)
            if field.type == "binary" and (not rule or rule.protects):
                # Only sent when explicitly allowed.
                continue
            if rule and rule.action == "block":
                self._remember_blocked(record, name, rule, run)
                run.mark(name, "block")
            elif field.type in RELATIONAL_TYPES:
                items, action = self._sanitize_relation(record[name], rule, run)
                if field.type == "many2one":
                    items = items[0] if items else False
                row[name] = items
                if action:
                    run.mark(name, action)
            elif rule and rule.protects and not is_empty(record[name], field):
                row[name] = self._mask_scalar(record, name, rule, run)
                run.mark(name, rule.action)
            elif field.type in TEXT_TYPES:
                run.put_text(row, name, convert_scalar(record[name], field))
            elif field.type in ("reference", "json", "properties"):
                self._put_structured(row, name, record[name], run)
            else:
                row[name] = convert_scalar(record[name], field)
        return row

    @api.model
    def _mask_scalar(self, record, field_name, rule, run):
        """Return the masked version of a non-empty, non-relational value."""
        field = record._fields[field_name]
        value = convert_scalar(record[field_name], field)
        if rule.action == "pseudonymize":
            return self._issue_token(record, field_name, str(value), rule, run)
        if rule.action == "scale" and field.type in NUMERIC_TYPES:
            scaled = value * run.vault.scale_factor
            return round(scaled) if field.type == "integer" else round(scaled, 2)
        if rule.action == "generalize" and field.type in DATE_TYPES:
            return value[:7]
        if rule.action == "generalize" and field.type in NUMERIC_TYPES:
            return bucket_label(value, rule.bucket_size)
        # Redact, as well as anything that cannot be applied to this field.
        if field.type in TEXT_TYPES:
            run.vault.remember_redacted(value)
        return REDACTED

    @api.model
    def _sanitize_relation(self, related, rule, run):
        """Return the outbound items of a relation and the action applied.

        Allowing a relation sends it, but the policy of the related model keeps
        protecting its label unless the rule explicitly ignores it.
        """
        readable_ids = set(related._filtered_access("read").ids)
        items = []
        action = False
        for record in related:
            item = {"id": record.id}
            items.append(item)
            label = record.display_name if record.id in readable_ids else False
            if not label:
                continue
            if rule and rule.action == "allow_label":
                run.put_text(item, "display_name", label, TextSettings(scan=False))
                continue
            label_rule = rule if rule and rule.protects else None
            label_rule = label_rule or run.resolver(record).label_rule(record._name)
            if not label_rule:
                run.put_text(item, "display_name", label)
                continue
            action = label_rule.action
            if run.settings.scan:
                self._register_known_values(record, run)
            if action == "pseudonymize":
                item["display_name"] = self._issue_token(
                    record, "display_name", label, label_rule, run
                )
                continue
            if not label_rule.implicit:
                run.vault.remember_redacted(label)
            if action != "block":
                item["display_name"] = REDACTED
        return items, action

    @api.model
    def _remember_blocked(self, record, field_name, rule, run):
        field = record._fields[field_name]
        if field.type in TEXT_TYPES:
            value = convert_scalar(record[field_name], field)
            if value:
                run.vault.remember_redacted(value)
        elif field.type in RELATIONAL_TYPES and not rule.implicit:
            for related in record[field_name]._filtered_access("read"):
                if related.display_name:
                    run.vault.remember_redacted(related.display_name)

    @api.model
    def _put_structured(self, container, key, value, run):
        """Store a nested value, sanitizing the text and records inside it."""
        if isinstance(value, models.BaseModel):
            items, _action = self._sanitize_relation(value.exists(), None, run)
            container[key] = items if len(items) > 1 else (items or [False])[0]
        elif isinstance(value, Mapping):
            mapping = run.put_mapping(container, key)
            for child_key, child in value.items():
                self._put_structured(mapping, str(child_key), child, run)
        elif isinstance(value, list | tuple):
            container[key] = [None] * len(value)
            for position, child in enumerate(value):
                self._put_structured(container[key], position, child, run)
        elif value is None or isinstance(value, bool | int | float):
            container[key] = value
        else:
            run.put_text(container, key, str(value))
