# Architecture

```mermaid
sequenceDiagram
    participant C as Caller (assistant, MCP, addon)
    participant E as ai.privacy.engine
    participant P as Policies
    participant N as NER service
    participant S as ai.privacy.session
    participant L as AI provider
    C->>E: sanitize_records(records, fields)
    E->>P: policy and rule of each field, by company of the record
    E->>N: texts (batch)
    N-->>E: entities
    E->>S: tokens, encrypted
    E-->>C: payload + session_key
    C->>L: payload
    L-->>C: reply with tokens
    C->>E: restore_response(reply, session_key)
    E->>S: decrypt, check owner
    E->>E: check access to the source of each token
    E-->>C: reply with the real values
```

| Piece | Responsibility |
|---|---|
| `models/ai_privacy_engine.py` | Public API, access checks, walk of fields and relations |
| `tools/policy_resolver.py` | Which rule applies to a field, also through related and computed fields |
| `tools/token_vault.py` | Tokens and their variants. It does not know how it is stored |
| `tools/text_scrubber.py` | Replacement of values in text: exact, partial, nicknames, typos |
| `tools/entities.py`, `tools/context_entities.py` | Rules: identifiers, names, credentials, health |
| `models/ai_privacy_session.py` | Encryption (Fernet), expiration and ownership of sessions |
| `ai_privacy_guard_ner` | Extends `_detect_entities_batch`; fails closed |

## Decisions

- **Deterministic first.** Policies and known values are exact; detection only adds to them.
- **Variants of a token** (`[PARTNER_01_B]`) restore each way of writing a value to itself.
- **The same grammar** neutralizes look-alikes in outbound text and reads tokens in replies,
  so that text cannot inject a token.
- **The session key** is only known by the caller: the database stores its hash, and the
  data encrypted with a key derived from it.
- **The detector is self-hosted**, as it sees the original texts.
- **Errors block.** Unknown fields, models without policy and a detector that does not
  answer stop the operation by default.
