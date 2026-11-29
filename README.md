# AI Privacy Guard for Odoo 19

Odoo 19 (Community) addon following OCA conventions to block, redact, scale, generalize, or reversibly pseudonymize sensitive model fields before sending payloads to AI/LLM providers or MCP servers.

> **Important (GDPR):** Pseudonymized data remains personal data under GDPR Recital 26. This module provides technical privacy-by-design and security controls (GDPR Articles 25 and 32), not anonymization or a legal compliance guarantee.

See [ai_privacy_guard/readme/DESCRIPTION.md](ai_privacy_guard/readme/DESCRIPTION.md) for full module documentation.

## Live Preview

Open **AI Privacy → Live Preview** (or click **Test AI Privacy** on any policy form) to compare raw Odoo record fields side by side with the sanitized JSON payload and simulate response restoration in real time.

<!-- ![Live Preview](docs/live_preview.gif) -->

## Running the Interactive Demo

```bash
docker compose -f docker-compose.dev.yml up
```

Then open `http://localhost:8069` and sign in with `admin` / `admin`.

## Running Tests with Docker

```bash
docker compose -f docker-compose.test.yml run --rm odoo
docker compose -f docker-compose.test.yml down -v
```

## AI entity recognition (optional)

`ai_privacy_guard_ner` adds a self-hosted language model ([GLiNER](https://github.com/urchade/GLiNER)) that finds the personal data rules cannot. See its [README](ai_privacy_guard_ner/README.rst).

## Assistant (optional)

`ai_privacy_guard_assistant` lets users ask an AI about a record. The provider only sees tokens; the answer is read with the real names. See its [README](ai_privacy_guard_assistant/README.rst).
