### Python API (from Odoo addons or MCP / AI connectors)

```python
engine = env["ai.privacy.engine"]

# 1. Sanitize a recordset before sending it to an LLM
result = engine.sanitize_records(
    partners,
    field_names=["name", "vat", "email", "parent_id", "comment"],
    context_source="oca_ai",
)
session_key = result["session_key"]
payload = result["records"]

# 2. Send `payload` to your LLM provider and receive `llm_reply`
# Example: "Customer [PARTNER_01] has no open risks."
restored = engine.restore_response(
    llm_reply,
    session_key,
    context_source="oca_ai",
)
```

### RPC Entry Point

External services (such as an MCP server) can call the model method directly over RPC:

```python
result = models.execute_kw(
    db, uid, password,
    "ai.privacy.engine", "sanitize",
    ["res.partner", partner_ids],
    {"field_names": ["name", "vat", "email"], "context_source": "mcp"},
)
```

> **Note:** `scale` and `generalize` actions are intentionally one-way transformations and are never reversed by `restore_response`.
