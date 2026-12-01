# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Reading of system parameters."""


def get_positive_int(env, key, default):
    """Return a parameter as an integer of at least 1."""
    value = env["ir.config_parameter"].sudo().get_str(key)
    if not value:
        return default
    try:
        return max(int(value), 1)
    except (TypeError, ValueError):
        return default
