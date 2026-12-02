# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

{
    "name": "AI Privacy Guard - Odoo AI",
    "summary": (
        "Protect personal data sent by the native AI modules of Odoo "
        "and restore tokens in responses and tool calls"
    ),
    "version": "19.0.1.0.0",
    "category": "Tools",
    "author": "jairogelpi",
    "website": "https://github.com/jairogelpi/ai-privacy",
    "license": "AGPL-3",
    "development_status": "Alpha",
    "maintainers": ["jairogelpi"],
    "depends": ["ai_privacy_guard", "ai"],
    "data": [
        "security/ai_privacy_llm_model_security.xml",
        "security/ir.model.access.csv",
        "views/ai_privacy_llm_model_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "auto_install": True,
    "post_load": "post_load",
}
