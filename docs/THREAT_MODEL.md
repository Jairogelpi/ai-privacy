# Threat model

## Assets

Personal data in Odoo, the mapping between tokens and values, and the key of the provider.

## Trust

Odoo, its database and the NER service are trusted. The AI provider, its replies, the
content of the records and the questions of the users are not.

| Threat | Mitigation | Residual risk |
|---|---|---|
| The provider learns personal data from fields | Policies; credentials blocked; computed and related fields inherit rules | A field left out of a deny list: use an allow list |
| ... or from free text | Known values, rules and model | **Detection is not perfect** ([benchmark](../benchmark)): block the field |
| ... or by linking sessions | Tokens are numbered, and scale factors drawn, anew in each session | Indirect descriptions of somebody |
| Text forges a token | Look-alikes are neutralized | — |
| A prompt injection asks for other data | Only the sanitized record is sent; replies cannot call anything | The reply may be misleading |
| A user restores what they cannot read | Access to the source is checked when restoring | — |
| The database is stolen | Encrypted sessions, hashed keys, short life | The records themselves are in it |
| The audit log leaks data | It stores names of fields and counts, not values | — |
| The detector fails | Nothing is sent by default | An administrator can choose otherwise |
| Hostile text exhausts the server | Bounded patterns, with tests of their time | Long texts are slow in the model |

## Out of scope

A malicious administrator, the security of the provider, and re-identification from the
facts that are sent.
