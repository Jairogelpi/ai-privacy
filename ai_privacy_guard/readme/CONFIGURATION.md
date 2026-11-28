1. Assign users who manage privacy rules to the **AI Privacy / Manager** group.
2. Open **AI Privacy → Policies** to review or customize the default GDPR base presets (`res.partner` and `res.partner.bank`), or create new policies for any non-transient model.
3. Choose between:
   * **Deny list**: all readable fields pass unless a rule masks or blocks them.
   * **Allow list**: all fields are blocked unless an explicit rule (`allow` or a masking action) is defined.
4. Enable **Scan Free Text** on a policy to scrub known sensitive strings (minimum 3 characters) that appear inside unmasked `char`, `text`, or `html` fields.
5. Optional system parameters (`ir.config_parameter`):
   * `ai_privacy_guard.session_ttl_minutes` (default: `60`): sliding expiration window for encrypted session mappings.
   * `ai_privacy_guard.audit_retention_days` (default: `180`): retention period cleaned daily by the scheduled garbage-collection cron.
