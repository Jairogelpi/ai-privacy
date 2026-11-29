# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Delete the scheduled action, replaced by the autovacuum."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref("ai_privacy_guard.ir_cron_ai_privacy_gc", raise_if_not_found=False)
    if cron:
        # Not deleted along with the scheduled action that delegates to it.
        action = cron.ir_actions_server_id
        cron.unlink()
        action.unlink()
