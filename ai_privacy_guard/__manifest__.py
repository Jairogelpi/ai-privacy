# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

{
    "name": "AI Privacy Guard",
    "summary": (
        "Block, redact, scale or reversibly pseudonymize Odoo fields "
        "before sending data to AI/LLM providers"
    ),
    "version": "19.0.1.5.0",
    "category": "Tools",
    "author": "jairogelpi",
    "website": "https://github.com/jairogelpi/ai-privacy",
    "license": "AGPL-3",
    "development_status": "Alpha",
    "maintainers": ["jairogelpi"],
    "depends": ["base_setup"],
    "external_dependencies": {"python": ["cryptography"]},
    "data": [
        "security/ai_privacy_security.xml",
        "security/ir.model.access.csv",
        "data/ai_privacy_config.xml",
        "data/ai_privacy_presets.xml",
        "views/ai_privacy_policy_views.xml",
        "views/ai_privacy_term_views.xml",
        "views/ai_privacy_audit_views.xml",
        "views/ai_privacy_preview_views.xml",
        "views/res_config_settings_views.xml",
        "views/ai_privacy_menus.xml",
    ],
    "demo": [
        "demo/ai_privacy_demo.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ai_privacy_guard/static/src/components/privacy_preview/*",
        ],
        "web.assets_unit_tests": [
            "ai_privacy_guard/static/tests/*",
        ],
    },
}
