# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json
import re
from unittest.mock import MagicMock, patch

from markupsafe import Markup

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

IAP_PATH = "odoo.addons.ai.models.ai_session.call_odoo_ai"
EMB_IAP_PATH = "odoo.addons.ai.models.ai_embedding.call_odoo_ai"
POST_PATH = "odoo.addons.ai_privacy_guard_ai.tools.custom_provider.requests.post"
TOKEN_RE = re.compile(r"\[PARTNER_\d+(?:_[A-Z]+)?\]")


def _http_ok(payload):
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = payload
    resp.text = json.dumps(payload)
    return resp


def _odoo20_completion(text):
    return {
        "result": {
            "role": "assistant",
            "content": [{"type": "text", "text": text}],
            "provider_metadata": {"provider": "iap"},
        }
    }


def _chat_ok(text):
    return _http_ok(
        {"choices": [{"message": {"role": "assistant", "content": text}}]}
    )


def _chat_tool_ok(name, call_id, args):
    return _http_ok(
        {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": call_id,
                                "type": "function",
                                "function": {
                                    "name": name,
                                    "arguments": json.dumps(args),
                                },
                            }
                        ],
                    }
                }
            ]
        }
    )


def _last_partner_token(payload):
    dumped = json.dumps(payload, ensure_ascii=False, default=str)
    found = TOKEN_RE.findall(dumped)
    return found[-1] if found else "[PARTNER_01]"


@tagged("post_install", "-at_install")
class TestOdoo20AiBridge(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        params = cls.env["ir.config_parameter"].sudo()
        params.set_str("ai_privacy_guard.models_without_policy", "scrub")
        params.set_str("ai_privacy_guard_ner.url", "")
        params.set_str("ai_privacy_guard_ai.custom_provider_enabled", "False")

        Policy = cls.env["ai.privacy.policy"]
        Policy.search([]).write({"active": False})
        get_f = cls.env["ir.model.fields"]._get
        get_m = cls.env["ir.model"]._get_id

        cls.partner_policy = Policy.create(
            {
                "name": "Odoo 20 Bridge Contacts Policy",
                "model_id": get_m("res.partner"),
                "mode": "denylist",
                "apply_on_free_text": True,
                "extended_detection": True,
                "rule_ids": [
                    Command.create(
                        {
                            "field_id": get_f("res.partner", "name").id,
                            "action": "pseudonymize",
                            "token_prefix": "PARTNER",
                        }
                    ),
                    Command.create(
                        {
                            "field_id": get_f("res.partner", "vat").id,
                            "action": "redact",
                        }
                    ),
                    Command.create(
                        {
                            "field_id": get_f("res.partner", "email").id,
                            "action": "redact",
                        }
                    ),
                    Command.create(
                        {
                            "field_id": get_f("res.partner", "phone").id,
                            "action": "redact",
                        }
                    ),
                    Command.create(
                        {
                            "field_id": get_f("res.partner", "street").id,
                            "action": "block",
                        }
                    ),
                ],
            }
        )

        cls.partner_name = "Perfumes Azahar S.L."
        cls.partner = cls.env["res.partner"].create(
            {
                "name": cls.partner_name,
                "vat": "ESB98765432",
                "email": "compras@perfumes-azahar.es",
                "phone": "+34 611 223 344",
                "street": "Calle Sierpes 42",
                "city": "Sevilla",
                "comment": Markup(
                    "<p>Hablar con Carmen Echevarría al +34 677 889 900. "
                    "Literal: [PARTNER_01]</p>"
                ),
            }
        )
        cls.agent = cls.env["ai.agent"].create(
            {
                "name": "Odoo 20 Privacy Agent",
                "system_prompt": "You are a helpful ERP assistant.",
            }
        )
        cls.SECRETS = (
            "Azahar",
            "ESB98765432",
            "compras@perfumes-azahar.es",
            "611 223 344",
            "Calle Sierpes 42",
            "677 889 900",
            "Carmen Echevarría",
        )

    def _assert_clean_payload(self, payload):
        dumped = json.dumps(payload, ensure_ascii=False, default=str)
        for secret in self.SECRETS:
            self.assertNotIn(
                secret.lower(), dumped.lower(), f"Leaked {secret!r} in {dumped}"
            )
        return dumped

    def test_01_direct_response_iap_scrub_and_restore(self):
        captured = []

        def fake_iap(_env, _route, params, **_kw):
            captured.append(params)
            tok = _last_partner_token(params["messages"])
            return _odoo20_completion(f"El cliente {tok} está en Sevilla.")

        with patch(IAP_PATH, side_effect=fake_iap):
            ctx = self.partner._ai_serialize_fields_data()
            parts = self.agent._generate_single_response(
                [{"type": "text", "text": f"Resume a {self.partner_name}"}],
                extra_instructions=ctx,
            )

        self.assertEqual(len(captured), 1)
        self._assert_clean_payload(captured[0])
        self.assertIn(self.partner_name, parts[0]["text"])
        self.assertIn("Sevilla", parts[0]["text"])

    def test_02_custom_provider_chat_tools_and_responses(self):
        CustomModel = self.env["ai.privacy.llm.model"]
        groq_m = CustomModel.create(
            {
                "name": "Groq Test",
                "base_url": "https://api.groq.com/openai/v1",
                "model_name": "openai/gpt-oss-120b",
                "api_key": "gsk-test-20",
            }
        )
        self.agent.ai_privacy_custom_model_id = groq_m

        tool = self.env["ir.actions.server"].create(
            {
                "name": "Privacy Search Tool 20",
                "ai_tool_name": "privacy_search_tool_20",
                "model_id": self.env["ir.model"]._get_id("ai.tool"),
                "state": "code",
                "use_in_ai": True,
                "ai_tool_description": "Search contacts",
                "ai_tool_schema": json.dumps(
                    {
                        "type": "object",
                        "properties": {"domain": {"type": "string"}},
                        "required": ["domain"],
                    }
                ),
                "code": (
                    "ai['result'] = record._ai_tool_search("
                    "'res.partner', domain=domain, "
                    "fields=['name', 'vat', 'street', 'city'])"
                ),
            }
        )

        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append({"url": url, "headers": headers, "body": json})
            tok = _last_partner_token(json["messages"][1:])
            if len(calls) == 1:
                return _chat_tool_ok(
                    tool.ai_tool_name,
                    "call_20_1",
                    {"domain": f"[('name', '=', '{tok}')]"},
                )
            return _chat_ok(f"Encontrado {tok} en Sevilla.")

        with patch(POST_PATH, side_effect=fake_post):
            parts = self.env["ai.session"]._get_direct_response(
                instructions="You are helpful.",
                message=[{"type": "text", "text": f"Busca {self.partner_name}"}],
                tools=tool,
                agent_id=self.agent.id,
            )

        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertEqual(
                call["url"], "https://api.groq.com/openai/v1/chat/completions"
            )
            self.assertEqual(call["headers"]["Authorization"], "Bearer gsk-test-20")
            self.assertEqual(call["body"]["model"], "openai/gpt-oss-120b")
            self._assert_clean_payload(call["body"])
        self.assertIn("[REDACTED]", calls[1]["body"]["messages"][-1]["content"])
        self.assertIn(self.partner_name, parts[0]["text"])

        with patch(POST_PATH, return_value=_chat_ok("OK")):
            notif = groq_m.action_test_connection()
        self.assertEqual(notif["params"]["type"], "success")

        groq_m.api_mode = "responses"
        resp_calls = []

        def fake_resp(url, headers=None, json=None, timeout=None):
            resp_calls.append({"url": url, "body": json})
            tok = _last_partner_token(json["input"])
            return _http_ok(
                {
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": f"OK {tok}"}],
                        }
                    ]
                }
            )

        with patch(POST_PATH, side_effect=fake_resp):
            out = self.agent._generate_single_response(
                [{"type": "text", "text": f"Hola {self.partner_name}"}]
            )
        self.assertEqual(
            resp_calls[0]["url"], "https://api.groq.com/openai/v1/responses"
        )
        self._assert_clean_payload(resp_calls[0]["body"])
        self.assertIn(self.partner_name, out[0]["text"])

    def test_03_write_tools_restore_tokens_and_read_group_scales(self):
        ai_tool = self.env["ai.tool"]
        search_res = ai_tool._ai_tool_search(
            "res.partner",
            domain=f"[('id', '=', {self.partner.id})]",
            fields=["name", "vat", "street", "city"],
        )
        self._assert_clean_payload(search_res)
        tok = search_res["response"]["records"][0]["name"]
        self.assertTrue(tok.startswith("[PARTNER_"))

        # Update using token in domain and value -> must restore real name in DB!
        upd_ctx = {"tool_request_confirmed": True, "auto_confirm": True}
        ai_tool._ai_tool_update_records(
            upd_ctx,
            explanation=f"Update {tok}",
            preview_menus=[],
            updates=[
                {
                    "model_name": "res.partner",
                    "domain": f"[('name', '=', '{tok}')]",
                    "changes": [{"field": "comment", "value": f"Revisado para {tok}"}],
                }
            ],
        )
        self.assertIn(self.partner_name, self.partner.comment)
        self.assertNotIn(tok, self.partner.comment)

        # Create using token -> DB gets real name, LLM response gets scrubbed!
        create_res = ai_tool._ai_tool_create_records(
            {"tool_request_confirmed": True},
            explanation=f"Create branch for {tok}",
            preview_menu_id=None,
            model_name="res.partner",
            values=[
                {
                    "field_values": [
                        {"field": "name", "value": f"Sucursal de {tok}"},
                        {"field": "city", "value": "Málaga"},
                    ]
                }
            ],
        )
        self._assert_clean_payload(create_res["response"])
        created = self.env["res.partner"].search(
            [("city", "=", "Málaga")], order="id desc", limit=1
        )
        self.assertEqual(created.name, f"Sucursal de {self.partner_name}")

    def test_04_ai_fields_virtual_record_and_json_schema(self):
        from odoo.addons.ai.utils.ai_fields_tools import get_ai_value

        CustomModel = self.env["ai.privacy.llm.model"]
        ollama = CustomModel.create(
            {
                "name": "Ollama Default",
                "base_url": "http://localhost:11434/v1",
                "model_name": "qwen2.5",
                "is_default": True,
            }
        )
        quoted = self.env["res.partner"].create(
            {
                "name": 'Perfumes "Azahar" Sur S.L.',
                "vat": "ESB98765432",
                "street": "Calle Sierpes 42",
            }
        )
        draft = quoted.new(
            {"comment": "<p>Borrador con Carmen Echevarría</p>"},
            origin=quoted,
        )
        captured = []

        def fake_schema(url, headers=None, timeout=None, **kwargs):
            body = kwargs.get("json")
            captured.append({"url": url, "headers": headers, "body": body})
            user_msg = body["messages"][-1]["content"]
            match = re.search(r'"name":\s*"(\[PARTNER_\d+\])"', user_msg)
            tok = match.group(1) if match else _last_partner_token(body["messages"][1:])
            return _chat_ok(
                json.dumps(
                    {
                        "value": f"Ficha de {tok} lista.",
                        "could_not_resolve": False,
                        "unresolved_cause": None,
                    }
                )
            )

        with patch(POST_PATH, side_effect=fake_schema):
            val = get_ai_value(
                draft,
                {"type": "char", "name": "ref"},
                "Resume {{name}}, {{vat}}, {{street}}, {{comment}}",
                ["name", "vat", "street", "comment"],
                {},
            )
        self.assertEqual(
            captured[0]["url"], "http://localhost:11434/v1/chat/completions"
        )
        self.assertNotIn("Authorization", captured[0]["headers"])
        self.assertEqual(captured[0]["body"]["response_format"]["type"], "json_schema")
        self._assert_clean_payload(captured[0]["body"])
        self.assertEqual(val, 'Ficha de Perfumes "Azahar" Sur S.L. lista.')
        ollama.unlink()

    def test_05_mcp_tool_run_protection_and_audit(self):
        mcp_tool = self.env["ir.actions.server"].create(
            {
                "name": "MCP Search Contacts",
                "ai_tool_name": "mcp_search_contacts",
                "model_id": self.env["ir.model"]._get_id("ai.tool"),
                "state": "code",
                "use_in_ai": True,
                "code": (
                    "ai['result'] = record._ai_tool_search("
                    "'res.partner', domain=domain, "
                    "fields=['name', 'vat', 'street', 'city'])"
                ),
            }
        )
        res = mcp_tool._ai_tool_run(
            self.env["ai.tool"],
            {"domain": f"[('id', '=', {self.partner.id})]"},
            {"tool_request_confirmed": True},
        )
        self._assert_clean_payload(res)
        self.assertEqual(res["response"]["records"][0]["city"], "Sevilla")

        mcp_audits = (
            self.env["ai.privacy.audit"]
            .sudo()
            .search([("context_source", "=", "odoo_mcp")])
        )
        self.assertTrue(mcp_audits)
        self._assert_clean_payload(
            mcp_audits.read(["operation", "model_name", "fields_masked"])
        )

    def test_06_embeddings_multicompany_and_security_invariants(self):
        company_a = self.env.company
        company_b = self.env["res.company"].create({"name": "Isolated Co 20"})
        CustomModel = self.env["ai.privacy.llm.model"]

        m_a1 = CustomModel.create(
            {
                "name": "CoA Chat Only",
                "company_id": company_a.id,
                "base_url": "https://api.groq.com/openai/v1",
                "model_name": "openai/gpt-oss-120b",
                "api_key": "gsk-a1",
                "is_default": True,
                "use_for_embeddings": False,
            }
        )
        m_b1 = CustomModel.create(
            {
                "name": "CoB Exclusive",
                "company_id": company_b.id,
                "base_url": "https://openrouter.ai/api/v1",
                "model_name": "anthropic/claude-sonnet-4-5",
                "api_key": "sk-or-b1",
                "is_default": True,
            }
        )
        m_a2 = CustomModel.create(
            {
                "name": "CoA With Emb",
                "company_id": company_a.id,
                "base_url": "https://api.groq.com/openai/v1",
                "model_name": "openai/gpt-oss-120b",
                "is_default": True,
                "use_for_embeddings": True,
                "embedding_url": "http://embed-20:11434/v1",
                "embedding_model": "nomic-embed-text",
            }
        )
        self.assertFalse(m_a1.is_default)
        self.assertTrue(m_a2.is_default)
        self.assertTrue(m_b1.is_default)

        # Dedicated embeddings endpoint scrubs PII
        emb_calls = []

        def fake_post_emb(url, headers=None, json=None, timeout=None):
            emb_calls.append({"url": url, "body": json})
            return _http_ok({"data": [{"index": 0, "embedding": [0.1] * 8}]})

        with patch(POST_PATH, side_effect=fake_post_emb):
            out = self.env["ai.embedding"]._get_embeddings(
                [{"title": self.partner_name, "content": "compras@perfumes-azahar.es"}],
                model="dummy",
                mode="document",
            )
        self.assertEqual(emb_calls[0]["url"], "http://embed-20:11434/v1/embeddings")
        self.assertEqual(emb_calls[0]["body"]["model"], "nomic-embed-text")
        self._assert_clean_payload(emb_calls[0]["body"])
        self.assertEqual(len(out["embeddings"][0]), 8)

        # Chat-only default falls back to native IAP embeddings while scrubbing PII
        m_a1.is_default = True
        iap_emb = []

        def fake_iap_emb(_env, _route, params, **_kw):
            iap_emb.append(params)
            return {"embeddings": [[0.2] * 8]}

        with patch(EMB_IAP_PATH, side_effect=fake_iap_emb):
            self.env["ai.embedding"]._get_embeddings(
                [{"title": self.partner_name, "content": "ESB98765432"}],
                model="dummy",
                mode="query",
            )
        self._assert_clean_payload(iap_emb[0])

        # Cross-company custom model access blocked
        agent_b = self.env["ai.agent"].create(
            {"name": "Agent B", "ai_privacy_custom_model_id": m_b1.id}
        )
        user_a = new_test_user(
            self.env,
            "user_co_a_20",
            groups="base.group_user",
            company_id=company_a.id,
            company_ids=[Command.set([company_a.id])],
        )
        from odoo.addons.ai_privacy_guard_ai.tools.custom_provider import (
            resolve_custom_provider_config,
        )

        with self.assertRaises(AccessError):
            resolve_custom_provider_config(self.env(user=user_a), agent=agent_b)

        # Forbidden models blocked in tools
        with self.assertRaises(AccessError):
            self.env["ai.tool"]._ai_tool_search("ir.config_parameter", domain="[]")
        with self.assertRaises(AccessError):
            self.env["ai.tool"]._ai_tool_search("ai.privacy.llm.model", domain="[]")

        # Validation on bad URL
        with self.assertRaises(ValidationError):
            CustomModel.create(
                {"name": "Bad", "base_url": "ftp://bad", "model_name": "x"}
            )

    def test_07_block_binary_file_parts_in_ai_read(self):
        params = self.env["ir.config_parameter"].sudo()
        fake_parts = [
            {"type": "text", "text": f"Nota de {self.partner_name}"},
            {"type": "file", "data": "JVBERi0xLjQ=", "mimetype": "application/pdf"},
            {"type": "image_url", "url": "data:image/png;base64,AAAA"},
        ]

        def fake_super_read(_self, fnames=None, files_parts=None, files_checksums=None):
            base = list(files_parts or ())
            return (
                [{"id": self.partner.id, "name": self.partner_name}],
                base + [dict(p) for p in fake_parts],
                set(files_checksums or ()),
            )

        target = "odoo.addons.ai.models.models.Model._ai_read"
        # Default: block_file_attachments = True -> only scrubbed text parts survive
        params.set_bool("ai_privacy_guard_ai.block_file_attachments", True)
        with patch(target, side_effect=fake_super_read, autospec=True):
            _vals, out_parts, _cs = self.partner._ai_read(["name"])
        self.assertEqual(len(out_parts), 1)
        self.assertEqual(out_parts[0]["type"], "text")
        self._assert_clean_payload(out_parts)

        # Explicitly disabled -> binary parts preserved, text still scrubbed
        params.set_bool("ai_privacy_guard_ai.block_file_attachments", False)
        with patch(target, side_effect=fake_super_read, autospec=True):
            _vals, out_parts, _cs = self.partner._ai_read(["name"])
        self.assertEqual(len(out_parts), 3)
        self._assert_clean_payload(out_parts[0])
        params.set_bool("ai_privacy_guard_ai.block_file_attachments", True)
