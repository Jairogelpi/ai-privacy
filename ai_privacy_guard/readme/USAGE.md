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
    db,
    uid,
    password,
    "ai.privacy.engine",
    "sanitize",
    ["res.partner", partner_ids],
    {"field_names": ["name", "vat", "email"], "context_source": "mcp"},
)
```

> **Note:** `scale` and `generalize` actions are intentionally one-way transformations and are never reversed by `restore_response`.

### Live Preview (OWL)

Users in the **AI Privacy / Manager** group can open **AI Privacy → Live Preview** or click **Test AI Privacy** inside any policy form to pick a real database record, inspect the exact outbound JSON payload with color-coded masking badges, and test restoring a simulated LLM response.

### Integration rules

* Tokens may have a suffix: `[PARTNER_01]` and `[PARTNER_01_B]` are two ways of writing the same contact. Keep both as they are.
* Text typed by users must go through `sanitize_text(text, session_key)` before it is sent.
* `restore_response` returns plain text: escape it before rendering it as HTML.
* Sending a model without policy raises an `AccessError` by default.
* Unknown fields and malformed arguments raise a `UserError`, rather than sending less than expected.
* `sanitize_records` can only be called from Python; use `sanitize` over RPC.
