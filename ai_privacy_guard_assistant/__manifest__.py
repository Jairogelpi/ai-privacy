# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

{
    "name": "AI Privacy Guard - Assistant",
    "summary": "Ask an AI about a record: it sees tokens, you read the real names",
    "version": "19.0.1.0.0",
    "category": "Tools",
    "author": "jairogelpi",
    "website": "https://github.com/jairogelpi/ai-privacy",
    "license": "AGPL-3",
    "development_status": "Alpha",
    "maintainers": ["jairogelpi"],
    "depends": ["ai_privacy_guard"],
    "external_dependencies": {"python": ["requests"]},
    "data": [
        "security/ai_privacy_assistant_security.xml",
        "security/ir.model.access.csv",
        "wizards/ai_privacy_ask_views.xml",
        "views/res_config_settings_views.xml",
    ],
}
