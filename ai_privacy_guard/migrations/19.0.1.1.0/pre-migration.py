# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

# Rules added to the shipped policy for contacts: XML id -> field.
NEW_PARTNER_RULES = {
    "preset_rule_partner_latitude": "partner_latitude",
    "preset_rule_partner_longitude": "partner_longitude",
}


def migrate(cr, version):
    _delete_sessions(cr)
    for xml_id, field_name in NEW_PARTNER_RULES.items():
        _adopt_rule(cr, xml_id, field_name)


def _delete_sessions(cr):
    """Drop the sessions of previous versions, which can no longer be decrypted.

    They are short-lived, and would prevent ``key_digest`` from being required.
    """
    cr.execute("DELETE FROM ai_privacy_session")


def _adopt_rule(cr, xml_id, field_name):
    """Keep the rule users already had for a field that now ships with one."""
    cr.execute(
        """
        INSERT INTO ir_model_data (module, name, model, res_id, noupdate)
        SELECT 'ai_privacy_guard', %s, 'ai.privacy.rule', rule.id, TRUE
          FROM ai_privacy_rule rule
          JOIN ir_model_data policy
            ON policy.model = 'ai.privacy.policy'
           AND policy.module = 'ai_privacy_guard'
           AND policy.name = 'preset_policy_res_partner'
           AND policy.res_id = rule.policy_id
         WHERE rule.field_name = %s
        ON CONFLICT DO NOTHING
        """,
        (xml_id, field_name),
    )
