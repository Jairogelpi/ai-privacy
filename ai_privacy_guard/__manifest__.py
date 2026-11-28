# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

{
    "name": "AI Privacy Guard",
    "summary": (
        "Block, redact, scale or reversibly pseudonymize Odoo fields "
        "before sending data to AI/LLM providers"
    ),
    "version": "19.0.1.0.0",
    "category": "Tools",
    "author": "jairogelpi, Odoo Community Association (OCA)",
    "website": "https://github.com/jairogelpi/ai-privacy",
    "license": "AGPL-3",
    "development_status": "Alpha",
    "maintainers": ["jairogelpi"],
    "depends": ["base"],
    "data": [
        "security/ai_privacy_security.xml",
        "security/ir.model.access.csv",
        "data/ai_privacy_config.xml",
        "data/ai_privacy_presets.xml",
        "data/ir_cron.xml",
        "views/ai_privacy_policy_views.xml",
        "views/ai_privacy_audit_views.xml",
        "views/ai_privacy_menus.xml",
    ],
    "installable": True,
    "application": False,
}
