# AI Privacy Guard for Odoo 19

Odoo 19 (Community) addon following OCA conventions to block, redact, scale, generalize, or reversibly pseudonymize sensitive model fields before sending payloads to AI/LLM providers or MCP servers.

> **Important (GDPR):** Pseudonymized data remains personal data under GDPR Recital 26. This module provides technical privacy-by-design and security controls (GDPR Articles 25 and 32), not anonymization or a legal compliance guarantee.

See [ai_privacy_guard/readme/DESCRIPTION.md](ai_privacy_guard/readme/DESCRIPTION.md) for full module documentation.

## Running Tests with Docker

```bash
docker compose -f docker-compose.test.yml run --rm odoo
docker compose -f docker-compose.test.yml down -v
```
