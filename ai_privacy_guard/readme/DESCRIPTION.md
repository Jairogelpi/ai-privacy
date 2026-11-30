Protect sensitive Odoo model fields before sending payloads to external AI/LLM providers or MCP servers.

Instead of fragile regex-only filters, **AI Privacy Guard** configures field-level policies directly on `ir.model.fields` and applies a provider-agnostic sanitization and restoration engine (`ai.privacy.engine`).

### Key capabilities

* **Field-level actions**:
  * `allow`: pass the field through. Text is still scrubbed, and allowing a relation does not disable the policy of the related model.
  * `allow_label`: pass a relation through with its label, ignoring the policy of the related model.
  * `block`: remove the field completely from the outbound payload.
  * `redact`: replace the value with `[REDACTED]` (irreversible).
  * `pseudonymize`: replace with deterministic per-session tokens (e.g. `[PARTNER_01]`) that can be restored in the LLM response.
  * `scale`: multiply numeric fields by a per-session secret factor so ratios and margins stay intact while absolute figures remain hidden (irreversible).
  * `generalize`: bucket numbers into ranges (e.g. `1000-2000`) or dates into `YYYY-MM` (irreversible).
* **Deny-list and allow-list modes**: enforce strict allow-list policies so newly added or `x_*` custom fields are blocked unless explicitly permitted.
* **Related & relational protection**: recursively resolves `related` / `_inherits` fields and masks `display_name` on `many2one`, `one2many`, and `many2many` relations according to the target model's policy.
* **Computed field protection**: fields computed from protected ones (`display_name`, `email_normalized`, `contact_address`...) inherit a rule, so they cannot be used as a bypass.
* **Credential protection**: technical models made of secrets are refused, and fields named like credentials (`password`, `access_token`...) are blocked unless explicitly allowed.
* **Multi-company**: each record follows the policy of its own company, not the one currently selected.
* **Free-text scrubbing & token injection defense**: neutralizes literal token-like patterns in outbound text and optionally scrubs known sensitive values inside unmasked text/HTML fields.
* **Extended detection**: partial names, typos, common nicknames, contacts mentioned anywhere, and well-formed emails, phones, IBANs, cards, IP addresses and Spanish VAT, social security and plate numbers of people who are not registered. Credentials and health data are found by the words around them, and a name that is detected once is found everywhere. Homonyms are told apart by context; when that is not possible, the token does not claim who it is.
* **Exact restoration**: each way of writing a value has its own variant of the token (`[PARTNER_01]`, `[PARTNER_01_B]`), which restores to the very same text.
* **Encrypted multi-worker sessions**: reversible mappings are stored Fernet-encrypted in PostgreSQL (the key is derived from the session key, which is only stored hashed) with sliding TTL and per-user ownership checks.
* **Access-checked restoration**: tokens are restored only when the calling user still passes record-level (`has_access('read')`) and field-level (`groups`) checks.
* **Metadata-only audit log**: records operation counts, field names, and truncated session references without ever persisting cleartext sensitive values.

### GDPR & Legal Notice

Pseudonymized data remains personal data under **GDPR Recital 26**. This module implements technical privacy-by-design and security safeguards (**GDPR Articles 25 and 32**); it does **not** constitute anonymization and does not by itself guarantee legal compliance.
