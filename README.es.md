# AI Privacy Guard para Odoo 19 y Odoo 20

**Usa cualquier IA con los datos de Odoo sin entregarle los datos personales de tus clientes.**
El proveedor solo ve etiquetas; el usuario lee la respuesta con los nombres reales.

| Versión de Odoo | Rama | Última Release | Novedades principales |
|---|---|---|---|
| **Odoo 20.0** | [`20.0`](https://github.com/Jairogelpi/odoo-ai-privacy/tree/20.0) | [`v20.0.1.1.0`](https://github.com/Jairogelpi/odoo-ai-privacy/releases/tag/v20.0.1.1.0) | Python 3.14, Owl 3, `ir.access`, `ai.session` sin *monkey-patches*, herramientas de escritura, `ai_fields` (`NewId` + bloqueo de `files_parts` binarios), servidor MCP nativo (`ai_mcp`), modelos OpenAI-compatibles multiempresa y Políticas Recomendadas en 1 clic |
| **Odoo 19.0** | [`19.0`](https://github.com/Jairogelpi/odoo-ai-privacy/tree/19.0) | [`v19.0.1.6.0`](https://github.com/Jairogelpi/odoo-ai-privacy/releases/tag/v19.0.1.6.0) | Bridge completo sobre `LLMApiService`, modelos OpenAI-compatibles multiempresa (0 créditos IAP), RAG `/embeddings` dedicado y NER local |

🇬🇧 [Read it in English](README.md)

![Pregunta respondida con los nombres reales; la IA solo recibió etiquetas](docs/images/ask.png)

## Cómo funciona

1. Las **políticas** dicen qué hacer con cada campo: permitir, bloquear, ocultar,
   seudonimizar, escalar o generalizar (con botón **Load Recommended Policies** en 1 clic
   para RRHH, Contabilidad, CRM, Ventas, Compras y Helpdesk).
2. Del **texto libre** se elimina todo lo que la sesión conoce y lo que detectan las reglas
   y un modelo de lenguaje alojado en tus servidores, sin acceso a Internet.
3. La **respuesta** (y los argumentos de herramientas de escritura en BD) se decodifican
   respetando los permisos `ir.access` de quien pregunta.

| Módulo | Qué hace |
|---|---|
| [`ai_privacy_guard`](ai_privacy_guard) | Políticas (con presets recomendados en 1 clic), motor, sesiones cifradas, auditoría, seguridad `ir.access` y Live Preview en Owl 3 |
| [`ai_privacy_guard_ai`](ai_privacy_guard_ai) | Protección automática para la IA nativa de Odoo 20 Enterprise (`ai.session` síncrono/asíncrono, herramientas de lectura/agregación/escritura, `ai_fields` con `NewId` y bloqueo de adjuntos binarios `files_parts`, servidor MCP nativo `ai_mcp` con auditoría `odoo_mcp`, RAG `/embeddings` y modelos OpenAI-compatibles multiempresa con 0 créditos IAP) |
| [`ai_privacy_guard_ner`](ai_privacy_guard_ner) | Detección de entidades con un modelo propio (GLiNER / Presidio). Si falla, no se envía nada (*fail-closed*) |
| [`ai_privacy_guard_assistant`](ai_privacy_guard_assistant) | «Preguntar a la IA» sobre cualquier registro con cualquier proveedor OpenAI-compatible |

## Protección nativa para Odoo 19 y Odoo 20 AI + MCP (`ai_privacy_guard_ai`)

Al instalarse junto a los módulos nativos de IA de Odoo Enterprise, `ai_privacy_guard_ai`
protege **de forma automática y transparente** todos los puntos de entrada de la IA sin
cambiar tus agentes ni tus flujos:

```mermaid
flowchart LR
    subgraph Entry["IA Nativa de Odoo 19 y 20"]
        AG["Agentes IA y Discuss<br/>(ai.session / LLMApiService)"]
        AF["AI Fields<br/>(borradores NewId y JSON Schema)"]
        TL["Herramientas Agénticas<br/>(search, read_group, create, update)"]
        MCP["Servidor MCP Nativo<br/>(ai_mcp · _ai_tool_run)"]
        RAG["RAG y Fuentes<br/>(ai.embedding)"]
    end

    subgraph Guard["ai_privacy_guard_ai (ORM puro)"]
        SC["Políticas + NER en texto libre<br/>Bloqueo de files_parts binarios<br/>Clave de sesión solo en RAM"]
        RS["Restauración en respuestas<br/>y antes de escribir en BD<br/>Auditoría (odoo_ai / odoo_mcp)"]
    end

    subgraph LLM["Proveedores LLM"]
        CUST["Modelos OpenAI-Compatibles<br/>Groq · OpenRouter · Ollama · vLLM<br/>(0 créditos IAP)"]
        IAP["Odoo IAP Nativo"]
    end

    Entry --> SC
    SC -->|"Solo tokens · 0 PII"| LLM
    LLM -->|"Tokens en respuesta / tool args"| RS
    RS -->|"Valores reales (con ir.access)"| Entry
```

* **IA agéntica de Odoo 20 (`ai.session`)**: intercepta sesiones síncronas y asíncronas
  por herencia ORM pura (sin *monkey-patches*).
* **Herramientas de escritura (`_ai_tool_create_records`, `_ai_tool_update_records`)**:
  restaura los tokens reales *antes* de escribir en PostgreSQL y vuelve a sanitizar la
  salida hacia el LLM.
* **Servidor MCP nativo (`ai_mcp`)**: protege `ir.actions.server._ai_tool_run` con clave
  de sesión solo en RAM y auditoría diferenciada `odoo_mcp`.
* **`ai_fields` y bloqueo binario**: sanitiza borradores `NewId` sin guardar y bloquea
  por defecto los adjuntos binarios (`files_parts`, PDFs/imágenes) en `_ai_read`.
* **Modelos custom multiempresa (0 créditos IAP)**: conecta Groq, OpenRouter, Mistral,
  Anthropic, DeepSeek, Ollama o vLLM desde **AI Privacy → Custom Models**, selecciónalos
  directamente en **AI → Agentes** (`/chat/completions` y `/responses`), prueba la
  conexión en 1 clic y configura opcionalmente un endpoint `/embeddings` propio para RAG.
* **Políticas recomendadas en 1 clic**: genera políticas listas para producción en las
  apps instaladas (`res.partner`, `hr.employee`, `account.move`, `crm.lead`, `sale.order`,
  `purchase.order`, `helpdesk.ticket`) desde **AI Privacy → Políticas**.

## Resultados y verificación

* **Detección en texto no visto**: sobre 85 textos y 375 entidades de personas no registradas
  en Odoo, oculta el **98,4 %** y altera solo el 2,8 % de las palabras normales
  ([`benchmark`](benchmark)). Ningún detector llega al 100 %: bloquea los campos donde un
  error no sea aceptable.
* **Tests y E2E**: 146 tests automatizados en Odoo 20.0 (Python + Owl 3 HOOT en Chrome
  desktop y mobile) y prueba E2E en vivo contra Groq (`openai/gpt-oss-120b`) con 0 fugas
  de PII y 0 créditos IAP consumidos.

## Pruébalo

```bash
docker compose -f docker-compose.dev.yml up
```

Abre <http://localhost:8069> (`admin` / `admin`) y ve a **AI Privacy → Live Preview**.

## Aviso legal

Los datos seudonimizados siguen siendo personales (RGPD, considerando 26). Es una medida
técnica (artículos 25 y 32): no es anonimización ni garantiza por sí sola el cumplimiento.

## Autor

[Jairo Gelpi](https://github.com/Jairogelpi) · AGPL-3.0 o posterior
