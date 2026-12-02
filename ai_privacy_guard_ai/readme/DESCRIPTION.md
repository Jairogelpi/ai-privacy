Protect personal data processed by the native AI modules of Odoo (``ai``, ``ai_fields``, ``ai_server_actions``, ``ai_crm``, ``ai_account``) through ``ai_privacy_guard``.

Outbound record snapshots, chatter histories, prompts, tool outputs, and embeddings are sanitized according to active privacy policies; reversible tokens in LLM answers and tool-call arguments are restored with the access rights of the calling user.

It also lets administrators register multiple custom OpenAI-compatible AI models (Anthropic, OpenRouter, Mistral, Groq, DeepSeek, Ollama, vLLM) under **AI Privacy → Custom Models** — with multi-company isolation, a **Test Connection** action, optional separate RAG `/embeddings` endpoints, and direct selection inside **AI → Agents**.
