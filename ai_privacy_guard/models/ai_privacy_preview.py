# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json

from odoo import api, models
from odoo.exceptions import AccessError, UserError

from ..tools.field_types import RELATIONAL_TYPES, TEXT_TYPES
from ..tools.values import convert_scalar

MAX_PREVIEW_ITEMS = 10


class AiPrivacyEngine(models.AbstractModel):
    """Support for the Live Preview client action."""

    _inherit = "ai.privacy.engine"

    @api.model
    def _check_preview_access(self):
        if not self.env.user.has_group("ai_privacy_guard.group_ai_privacy_manager"):
            raise AccessError(
                self.env._("Only AI Privacy Managers can use the Live Preview.")
            )

    @api.model
    def get_preview_models(self):
        self._check_preview_access()
        policies = (
            self.env["ai.privacy.policy"]
            .sudo()
            .search([("company_id", "in", [self.env.company.id, False])])
        )
        return [
            {"model": model.model, "name": model.name}
            for model in policies.model_id.sorted("name")
        ]

    @api.model
    def get_preview_data(self, model_name, res_id):
        self._check_preview_access()
        if not model_name or model_name not in self.env:
            raise UserError(self.env._("Unknown model: %s", model_name))
        record = self.env[model_name].browse(res_id).exists()
        if not record:
            raise UserError(self.env._("Record not found."))
        record.check_access("read")

        result = self.sanitize_records(record, context_source="manual_preview")
        row = result["records"][0]
        names = self._select_fields(record, None)
        # The labels of the fields themselves are not translated.
        labels = {
            name: description["string"]
            for name, description in record.fields_get(names, ["string"]).items()
        }
        preview_fields = [
            self._prepare_preview_field(record, name, row, result["masked"])
            | {"label": labels.get(name) or name}
            for name in names
            # Binary content is not worth showing.
            if record._fields[name].type != "binary"
        ]
        preview_fields.sort(
            key=lambda item: (not item["action"], item["label"].lower())
        )
        return {
            "model": model_name,
            "model_label": self.env["ir.model"].sudo()._get(model_name).name,
            "record_name": record.display_name,
            "session_key": result["session_key"],
            "payload": row,
            "fields": preview_fields,
        }

    @api.model
    def _prepare_preview_field(self, record, name, row, masked):
        field = record._fields[name]
        present = name in row
        action = masked.get(name, False)
        if (
            not action
            and present
            and field.type in TEXT_TYPES
            and row[name] != convert_scalar(record[name], field)
        ):
            action = "free_text"
        return {
            "name": name,
            "type": field.type,
            "raw": self._format_preview_raw(record, name),
            "sanitized": self._format_preview_value(row[name], field)
            if present
            else False,
            "present": present,
            "action": action,
        }

    @api.model
    def _format_preview_raw(self, record, name):
        field = record._fields[name]
        value = record[name]
        if field.type in RELATIONAL_TYPES:
            labels = value[:MAX_PREVIEW_ITEMS]._filtered_access("read")
            return self._join_preview_items(
                [label or "" for label in labels.mapped("display_name")], len(value)
            )
        if isinstance(value, models.BaseModel):  # reference
            return value.display_name or ""
        return self._format_preview_value(convert_scalar(value, field), field)

    @api.model
    def _format_preview_value(self, value, field=None):
        is_boolean = field is not None and field.type == "boolean"
        if value is None or (value is False and not is_boolean):
            return ""
        if isinstance(value, dict) and "id" in value:
            return value.get("display_name") or f"#{value['id']}"
        if isinstance(value, list):
            items = [self._format_preview_value(v) for v in value[:MAX_PREVIEW_ITEMS]]
            return self._join_preview_items(items, len(value))
        if isinstance(value, dict):
            return json.dumps(value, ensure_ascii=False)
        # Nothing but spaces, e.g. an address without data, looks empty.
        return str(value).strip()

    @api.model
    def _join_preview_items(self, items, total):
        text = ", ".join(items)
        hidden = total - MAX_PREVIEW_ITEMS
        return f"{text} …(+{hidden})" if hidden > 0 else text
