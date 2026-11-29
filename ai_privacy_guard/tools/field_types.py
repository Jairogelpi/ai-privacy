# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Kinds of fields that are handled alike."""

NUMERIC_TYPES = frozenset({"integer", "float", "monetary"})
TEXT_TYPES = frozenset({"char", "text", "html"})
DATE_TYPES = frozenset({"date", "datetime"})
RELATIONAL_TYPES = frozenset({"many2one", "one2many", "many2many"})
