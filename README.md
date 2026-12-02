# AI Privacy Guard for Odoo 20

[![CI](https://github.com/Jairogelpi/odoo-ai-privacy/actions/workflows/ci.yml/badge.svg?branch=20.0)](https://github.com/Jairogelpi/odoo-ai-privacy/actions/workflows/ci.yml)
[![Security](https://github.com/Jairogelpi/odoo-ai-privacy/actions/workflows/security.yml/badge.svg?branch=20.0)](https://github.com/Jairogelpi/odoo-ai-privacy/actions/workflows/security.yml)
[![Release](https://img.shields.io/github/v/release/Jairogelpi/odoo-ai-privacy)](https://github.com/Jairogelpi/odoo-ai-privacy/releases)
[![Odoo 20.0](https://img.shields.io/badge/Odoo-20.0-714B67)](https://www.odoo.com)
[![License: AGPL-3](https://img.shields.io/badge/license-AGPL--3-blue)](LICENSE)

**Use any AI with the data of Odoo without giving it your customers' personal data.**
The provider only sees tokens; the user reads the answer with the real names.

| Odoo Version | Branch | Latest Release | Highlights |
|---|---|---|---|
| **Odoo 20.0** | [`20.0`](https://github.com/Jairogelpi/odoo-ai-privacy/tree/20.0) | [`v20.0.1.1.0`](https://github.com/Jairogelpi/odoo-ai-privacy/releases/tag/v20.0.1.1.0) | Python 3.14, Owl 3, `ir.access`, pure-ORM `ai.session`, write tools, `ai_fields` (`NewId` + binary `files_parts` blocking), native MCP (`ai_mcp`), custom OpenAI-compatible models, 1-click Recommended Policies |
| **Odoo 19.0** | [`19.0`](https://github.com/Jairogelpi/odoo-ai-privacy/tree/19.0) | [`v19.0.1.6.0`](https://github.com/Jairogelpi/odoo-ai-privacy/releases/tag/v19.0.1.6.0) | Full `LLMApiService` bridge, multi-company custom OpenAI-compatible models (0 IAP credits), dedicated RAG `/embeddings`, NER sidecar |

🇪🇸 [Léelo en español](README.es.md)

![A question answered with the real names, while the AI only received tokens](docs/images/ask.png)

## How it works

```mermaid
flowchart LR
    U([User]) -->|question| E
    subgraph Odoo["Your Odoo"]
        R[(Record)] --> E["Privacy engine<br/>policies · rules · access rights"]
        E <-->|texts| N["NER model<br/>self-hosted, no Internet"]
        E <--> S[("Encrypted session<br/>token ↔ value")]
        E --> A[(Audit log<br/>no values)]
    end
    E -->|"Call [PERSON_01] at [PHONE_01]"| L[[AI provider]]
    L -->|"[PERSON_01] wants a discount"| E
    E -->|"Aitziber wants a discount"| U
```

1. **Policies** say what to do with each field: allow, block, redact, pseudonymize, scale
   or generalize.
2. **Free text** is scrubbed of everything the session knows, and of what rules and a
   self-hosted language model detect.
3. The **answer** is restored with the access rights of whoever asks.

## Modules

| Module | What it does |
|---|---|
| [`ai_privacy_guard`](ai_privacy_guard) | Policies (with 1-click Recommended Policies for HR, Accounting, CRM, Sales, Purchase & Helpdesk), engine, encrypted sessions, audit log, Owl 3 Live Preview, Odoo 20 `ir.access` security |
| [`ai_privacy_guard_ai`](ai_privacy_guard_ai) | Automatic protection for Odoo 20 Enterprise AI (`ai.session` sync/async, read/aggregate/write tools, `ai_fields` virtual `NewId` & binary `files_parts` blocking, native MCP server `ai_mcp` with `odoo_mcp` audit, RAG `/embeddings`, and multi-company custom OpenAI-compatible models with 0 IAP credits) |
| [`ai_privacy_guard_ner`](ai_privacy_guard_ner) | Entity recognition with a self-hosted model (GLiNER, or any Presidio-compatible service). If it fails, nothing is sent |
| [`ai_privacy_guard_assistant`](ai_privacy_guard_assistant) | "Ask the AI" about a record, with any provider that has the chat API of OpenAI |

## Native Odoo 19 & Odoo 20 AI + MCP Protection (`ai_privacy_guard_ai`)

When installed alongside Odoo Enterprise's native `ai` suite, `ai_privacy_guard_ai`
protects every AI entry point **automatically and transparently** — with zero changes
to your agents, prompts, or workflows:

```mermaid
flowchart LR
    subgraph Entry["Odoo 19 & 20 Native AI"]
        AG["AI Agents & Discuss<br/>(ai.session / LLMApiService)"]
        AF["AI Fields<br/>(NewId drafts & JSON schema)"]
        TL["Agentic Tools<br/>(search, read_group, create, update)"]
        MCP["Native MCP Server<br/>(ai_mcp · _ai_tool_run)"]
        RAG["RAG & Sources<br/>(ai.embedding)"]
    end

    subgraph Guard["ai_privacy_guard_ai (Pure ORM)"]
        SC["Policy scrub + Free-text NER<br/>Block binary files_parts<br/>RAM-only session key"]
        RS["Restore tokens in replies<br/>& before DB write tools<br/>Audit log (odoo_ai / odoo_mcp)"]
    end

    subgraph LLM["LLM Providers"]
        CUST["Custom OpenAI-Compatible<br/>Groq · OpenRouter · Ollama · vLLM<br/>(0 IAP credits)"]
        IAP["Odoo Native IAP"]
    end

    Entry --> SC
    SC -->|"Tokens only · 0 PII"| LLM
    LLM -->|"Tokens in answer / tool args"| RS
    RS -->|"Real values (access-checked)"| Entry
```

* **Odoo 20 Agentic AI (`ai.session`)**: intercepts both synchronous direct responses
  and stateful asynchronous sessions cleanly via ORM inheritance (no monkey-patching).
* **Write Tools (`_ai_tool_create_records`, `_ai_tool_update_records`)**: restores
  pseudonymized tokens *before* writing to PostgreSQL and re-scrubs tool outputs
  returned to the LLM.
* **Native MCP Server (`ai_mcp`)**: intercepts `ir.actions.server._ai_tool_run` with
  RAM-only session keys and dedicated `odoo_mcp` audit entries.
* **`ai_fields` & Binary Protection**: sanitizes unsaved `NewId` drafts and strips
  binary PDFs/images (`files_parts`) by default before context leaves Odoo.
* **Multi-Company Custom Models (0 IAP credits)**: register Groq, OpenRouter, Mistral,
  Anthropic, DeepSeek, Ollama, or vLLM under **AI Privacy → Custom Models**, pick them
  directly on **AI → Agents** (`/chat/completions` & `/responses`), test connectivity in
  one click, and optionally configure a dedicated `/embeddings` endpoint for RAG.
* **1-Click Recommended Policies**: generate ready-to-use policies for installed
  business apps (`res.partner`, `hr.employee`, `account.move`, `crm.lead`, `sale.order`,
  `purchase.order`, `helpdesk.ticket`) directly from **AI Privacy → Policies**.

## Does it work?

| Free text of people who are *not* registered in Odoo | Hidden |
|---|---|
| Unseen corpus: 85 texts, 375 entities | **98.4 %** |
| Ordinary words altered | 2.8 % |

The method, the scripts and the limits are in [`benchmark`](benchmark). It is not 100 %,
and no detector is: block the fields where a leak is not acceptable.

## Try it

```bash
docker compose -f docker-compose.dev.yml up
```

Open <http://localhost:8069> (`admin` / `admin`) and go to **AI Privacy → Live Preview**:

![Live Preview: real data next to what is sent](docs/images/preview.png)

## Use it from your own module

```python
engine = env["ai.privacy.engine"]
result = engine.sanitize_records(partners, ["name", "email", "comment"])
reply = your_llm(result["records"])
answer = engine.restore_response(reply, result["session_key"])
```

## Engineering

* **Tests**: 146 automated tests on Odoo 20.0 (Python + Owl 3 Hoot JS in headless Chrome
  desktop & mobile), including fuzzing, hostile inputs, binary attachment blocking,
  native MCP audit, and live E2E verification against Groq (`openai/gpt-oss-120b`) with
  0 PII leaks and 0 IAP credits consumed.
* **CI**: lint (ruff, pylint-odoo), tests of the core alone and of every module, upgrade
  from the previous release, secret scan, CodeQL and Trivy.
* **CD**: each tag publishes the modules and the NER image, with build provenance.
* **Docs**: [architecture](docs/ARCHITECTURE.md), [threat model](docs/THREAT_MODEL.md),
  [changelog](CHANGELOG.md), [contributing](CONTRIBUTING.md), [security](SECURITY.md).

## Legal notice

Pseudonymized data is still personal data (GDPR, Recital 26). This is a technical
safeguard (Articles 25 and 32): it is not anonymization, nor does it guarantee
compliance by itself. The project is in alpha and has had no external audit.

## Author

[Jairo Gelpi](https://github.com/jairogelpi) · AGPL-3.0 or later
