# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Conversion of field values to what can leave the database."""

import math
import re

from odoo import fields
from odoo.tools import html2plaintext

from .field_types import NUMERIC_TYPES

# Plain text conversion turns these tags into characters that would split names.
INLINE_TAG_RE = re.compile(r"</?(?:b|strong|i|em|u|s)(?:\s[^>]*)?/?>", re.IGNORECASE)

def _convert_binary(value):
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    for attr in ("read_bytes", "read"):
        reader = getattr(value, attr, None)
        if callable(reader):
            raw = reader()
            return (
                raw.decode("utf-8", errors="replace")
                if isinstance(raw, (bytes, bytearray))
                else str(raw)
            )
    if hasattr(value, "__bytes__"):
        return bytes(value).decode("utf-8", errors="replace")
    opener = getattr(value, "open", None)
    if callable(opener):
        with opener() as fh:
            raw = fh.read()
            return (
                raw.decode("utf-8", errors="replace")
                if isinstance(raw, (bytes, bytearray))
                else str(raw)
            )
    return str(value)


TRUTHY_CONVERTERS = {
    "html": lambda value: html2plaintext(INLINE_TAG_RE.sub("", value)).strip(),
    "date": fields.Date.to_string,
    "datetime": fields.Datetime.to_string,
    "many2one_reference": int,
    "binary": _convert_binary,
}


def convert_scalar(value, field):
    """Return the JSON-serializable version of a non-relational value."""
    if field.type in NUMERIC_TYPES:
        return False if value is None else value
    if field.type == "boolean":
        return bool(value)
    return TRUTHY_CONVERTERS.get(field.type, str)(value) if value else False


def is_empty(value, field):
    if field.type in NUMERIC_TYPES:
        return value is False or value is None
    return field.type != "boolean" and not value


def format_number(number):
    """Format without exponent: ranges of big amounts must stay readable."""
    text = f"{number:.6f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def bucket_label(value, size):
    low = math.floor(value / size) * size
    return f"{format_number(low)}-{format_number(low + size)}"
