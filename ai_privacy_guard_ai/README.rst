==========================
AI Privacy Guard - Odoo AI
==========================

Protect personal data processed by the native AI modules of Odoo (``ai``,
``ai_fields``, ``ai_server_actions``, ``ai_crm``, ``ai_account``) through
``ai_privacy_guard``.

Outbound record snapshots, chatter histories, prompts, tool outputs, and
embeddings are sanitized according to active privacy policies; reversible
tokens in LLM answers and tool-call arguments are restored with the access
rights of the calling user.

Custom OpenAI-Compatible Models
===============================

Administrators can configure multiple OpenAI-compatible providers (Anthropic,
OpenRouter, Mistral, Groq, DeepSeek, Ollama, vLLM, or LiteLLM) under
**AI Privacy → Custom Models** (or **Settings → AI Privacy → Odoo AI Custom
Provider**):

- Every active model appears directly in the **LLM Model** selector of
  **AI → Agents**, scoped by company (multi-company supported).
- Supports both ``/chat/completions`` and ``/responses`` API formats, tool
  calling, and JSON schema outputs (``ai_fields``) without requiring OpenAI or
  Google API keys.
- Includes a **Test Connection** button, a single **Default Fallback** option
  per company (for ``ai_fields`` and server actions), and an optional dedicated
  **Embeddings (RAG / Sources)** configuration for providers that do not expose
  ``/embeddings``.
