# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import json
import re
from unittest.mock import patch

from markupsafe import Markup

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

REQUEST_PATH = "odoo.addons.ai.utils.llm_api_service.LLMApiService._request"
TOKEN_RE = re.compile(r"\[PARTNER_\d+(?:_[A-Z]+)?\]")


def _openai_msg(text):
    return {
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": text}]}
        ],
        "usage": {"input_tokens": 10, "output_tokens": 10},
    }


def _openai_tool_call(name, call_id, arguments):
    return {
        "output": [
            {
                "type": "function_call",
                "name": name,
                "call_id": call_id,
                "arguments": json.dumps(arguments),
            }
        ],
        "usage": {"input_tokens": 10, "output_tokens": 10},
    }


def _gemini_msg(text):
    return {
        "candidates": [{"content": {"parts": [{"text": text}]}}],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 10},
    }


def _chat_msg(text):
    return {
        "choices": [{"message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 10},
    }


def _chat_tool_call(name, call_id, arguments):
    return {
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
                                "arguments": json.dumps(arguments),
                            },
                        }
                    ],
                }
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 10},
    }


def _last_partner_token(body):
    """Extract the target partner token from the user prompt/context (not system)."""
    if isinstance(body.get("messages"), list):
        non_sys = [m for m in body["messages"] if m.get("role") != "system"]
        found = TOKEN_RE.findall(json.dumps(non_sys, ensure_ascii=False))
        if found:
            return found[-1]
    if "contents" in body:
        found = TOKEN_RE.findall(json.dumps(body["contents"], ensure_ascii=False))
        if found:
            return found[-1]
    if isinstance(body.get("input"), list) and len(body["input"]) > 1:
        found = TOKEN_RE.findall(json.dumps(body["input"][1:], ensure_ascii=False))
        if found:
            return found[-1]
    return TOKEN_RE.findall(json.dumps(body, ensure_ascii=False))[-1]


@tagged("post_install", "-at_install")
class TestOdooAiBridge(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        params = cls.env["ir.config_parameter"].sudo()
        params.set_param("ai.openai_key", "sk-test-dummy-openai")
        params.set_param("ai.google_key", "AIza-test-dummy-google")
        params.set_param("ai_privacy_guard.models_without_policy", "scrub")
        params.set_param("ai_privacy_guard_ner.url", "")

        Policy = cls.env["ai.privacy.policy"]
        Policy.search([]).write({"active": False})
        get_f = cls.env["ir.model.fields"]._get
        get_m = cls.env["ir.model"]._get_id

        cls.partner_policy = Policy.create(
            {
                "name": "Bridge Contacts Policy",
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
        cls.user_policy = Policy.create(
            {
                "name": "Bridge Users Policy",
                "model_id": get_m("res.users"),
                "mode": "denylist",
                "rule_ids": [
                    Command.create(
                        {
                            "field_id": get_f("res.users", "login").id,
                            "action": "redact",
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
                "comment": (
                    "<p>Hablar con Doña Carmen Echevarría al +34 677 889 900. "
                    "Literal injection attempt: [PARTNER_01]</p>"
                ),
            }
        )
        cls.partner.message_post(
            body=Markup(
                "<p>Correo de compras@perfumes-azahar.es para Perfumes Azahar S.L.</p>"
            )
        )

        cls.agent_openai = cls.env["ai.agent"].create(
            {
                "name": "Privacy Test Agent OpenAI",
                "llm_model": "gpt-4o",
                "response_style": "balanced",
                "system_prompt": "You are a helpful ERP assistant.",
            }
        )
        cls.agent_gemini = cls.env["ai.agent"].create(
            {
                "name": "Privacy Test Agent Gemini",
                "llm_model": "gemini-1.5-flash",
                "response_style": "balanced",
                "system_prompt": "You are a helpful Gemini ERP assistant.",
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

    def _assert_clean_payload(self, body):
        dumped = json.dumps(body, ensure_ascii=False, default=str)
        for secret in self.SECRETS:
            self.assertNotIn(
                secret.lower(), dumped.lower(), f"Leaked {secret!r} in {dumped}"
            )
        self.assertNotIn("\\u001e", dumped)
        self.assertNotIn("\\u001f", dumped)
        return dumped

    def test_01_direct_response_openai_and_gemini(self):
        captured = []

        def fake_openai(_svc, **kwargs):
            captured.append(kwargs["body"])
            p_tok = _last_partner_token(kwargs["body"])
            return _openai_msg(f"El cliente {p_tok} está en Sevilla.")

        with patch(REQUEST_PATH, autospec=True, side_effect=fake_openai):
            ctx = self.partner._ai_serialize_fields_data()
            res = self.agent_openai.get_direct_response(
                prompt=f"Resume la ficha de {self.partner_name}",
                context_message=ctx,
            )

        self.assertEqual(len(captured), 1)
        dumped = self._assert_clean_payload(captured[0])
        self.assertIn("(PARTNER_01)", dumped)
        self.assertIn(self.partner_name, res[0])

        captured_g = []

        def fake_gemini(_svc, **kwargs):
            captured_g.append(kwargs["body"])
            p_tok = _last_partner_token(kwargs["body"])
            return _gemini_msg(f"Gemini confirma: {p_tok}.")

        with patch(REQUEST_PATH, autospec=True, side_effect=fake_gemini):
            res_g = self.agent_gemini.get_direct_response(
                prompt=f"Consulta sobre {self.partner_name}",
                context_message=self.partner._ai_serialize_fields_data(),
            )
        self._assert_clean_payload(captured_g[0])
        self.assertIn(self.partner_name, res_g[0])

    def test_02_draft_channel_chatter_and_hostile_frontend_info(self):
        if not self.env["ai.composer"].search_count(
            [("interface_key", "=", "chatter_ai_button")]
        ):
            self.env["ai.composer"].create(
                {
                    "name": "Test Chatter Composer",
                    "interface_key": "chatter_ai_button",
                    "ai_agent": self.agent_openai.id,
                    "default_prompt": "Help with this record.",
                }
            )

        hostile_frontend = json.dumps(
            {
                "name": self.partner_name,
                "vat": "ESB98765432",
                "street": "Calle Sierpes 42",
                "email": "compras@perfumes-azahar.es",
            }
        )
        info = self.env["discuss.channel"].create_ai_draft_channel(
            caller_component="chatter_ai_button",
            channel_title="Test Draft",
            record_model="res.partner",
            record_id=self.partner.id,
            front_end_info=hostile_frontend,
        )
        channel = self.env["discuss.channel"].browse(info["ai_channel_id"])

        env_ctx_str = json.dumps(
            channel.sudo().ai_env_context or [], ensure_ascii=False
        )
        for secret in self.SECRETS:
            self.assertNotIn(secret.lower(), env_ctx_str.lower())

        user_msg = channel.message_post(
            body=Markup(f"<p>¿Qué sabemos de {self.partner_name}?</p>"),
            message_type="comment",
        )
        captured = []

        def fake_request(_svc, **kwargs):
            captured.append(kwargs["body"])
            p_tok = _last_partner_token(kwargs["body"])
            return _openai_msg(f"Resumen del chatter para {p_tok}: todo correcto.")

        with patch(REQUEST_PATH, autospec=True, side_effect=fake_request):
            channel.sudo().ai_agent_id._generate_response_for_channel(user_msg, channel)

        self.assertEqual(len(captured), 1)
        self._assert_clean_payload(captured[0])
        self.assertIn("Azahar", str(channel.message_ids[0].body))

    def test_03_tool_calling_loop_and_search_sanitization(self):
        tool_action = self.env["ir.actions.server"].create(
            {
                "name": "Search Contacts Tool",
                "model_id": self.env["ir.model"]._get_id("ai.agent"),
                "state": "code",
                "use_in_ai": True,
                "ai_tool_description": "Search contacts by domain",
                "ai_tool_schema": json.dumps(
                    {
                        "type": "object",
                        "properties": {
                            "domain": {"type": "string", "description": "JSON domain"}
                        },
                        "required": ["domain"],
                    }
                ),
                "code": (
                    "ai['result'] = record._ai_tool_search("
                    "'res.partner', domain=domain, "
                    "fields=['name', 'vat', 'email', 'street', 'city'])"
                ),
            }
        )
        topic = self.env["ai.topic"].create(
            {
                "name": "Test Search Topic",
                "tool_ids": [Command.set([tool_action.id])],
            }
        )
        self.agent_openai.topic_ids = [Command.set([topic.id])]

        captured_bodies = []
        step = {"n": 0}

        def fake_tool_loop(_svc, **kwargs):
            step["n"] += 1
            body = kwargs["body"]
            captured_bodies.append(body)
            p_tok = _last_partner_token(body)
            if step["n"] == 1:
                return _openai_tool_call(
                    f"action_{tool_action.id}",
                    "call_search_1",
                    {"domain": json.dumps([["name", "=", p_tok]])},
                )
            return _openai_msg(f"Encontrado {p_tok} en Sevilla.")

        with patch(REQUEST_PATH, autospec=True, side_effect=fake_tool_loop):
            replies = self.agent_openai.get_direct_response(
                prompt=f"Busca los datos de {self.partner_name}"
            )

        self.assertEqual(step["n"], 2)
        for b in captured_bodies:
            self._assert_clean_payload(b)
        step2_str = json.dumps(captured_bodies[1], ensure_ascii=False)
        self.assertIn("Sevilla", step2_str)
        self.assertIn("[REDACTED]", step2_str)
        self.assertIn(self.partner_name, replies[0])

    def test_04_ai_fields_virtual_record_and_json_schema_restoration(self):
        if "ai_fields" not in self.env["ir.module.module"]._installed():
            self.skipTest("ai_fields not installed")

        from odoo.addons.ai_fields.tools import get_ai_value

        captured = []

        def fake_ai_field(_svc, **kwargs):
            captured.append(kwargs["body"])
            p_tok = _last_partner_token(kwargs["body"])
            structured = {
                "value": f"Ficha comercial de {p_tok} revisada.",
                "could_not_resolve": False,
                "unresolved_cause": None,
            }
            return _openai_msg(json.dumps(structured))

        quoted_partner = self.env["res.partner"].create(
            {
                "name": 'Perfumes "Azahar" Sur S.L.',
                "vat": "ESB98765432",
                "street": "Calle Sierpes 42",
            }
        )
        draft_partner = quoted_partner.new(
            {"comment": "<p>Cambio borrador con Carmen Echevarría</p>"},
            origin=quoted_partner,
        )
        with patch(REQUEST_PATH, autospec=True, side_effect=fake_ai_field):
            val = get_ai_value(
                draft_partner,
                "char",
                "Genera resumen usando {{name}}, {{vat}}, {{street}} y {{comment}}",
                ["name", "vat", "street", "comment"],
                {},
            )

        self.assertEqual(len(captured), 1)
        self._assert_clean_payload(captured[0])
        self.assertEqual(val, 'Ficha comercial de Perfumes "Azahar" Sur S.L. revisada.')

    def test_05_crm_sale_account_and_server_actions(self):
        get_f = self.env["ir.model.fields"]._get
        get_m = self.env["ir.model"]._get_id

        if "crm.lead" in self.env:
            self.env["ai.privacy.policy"].create(
                {
                    "name": "Bridge CRM Policy",
                    "model_id": get_m("crm.lead"),
                    "mode": "denylist",
                    "rule_ids": [
                        Command.create(
                            {
                                "field_id": get_f("crm.lead", "expected_revenue").id,
                                "action": "scale",
                            }
                        ),
                        Command.create(
                            {
                                "field_id": get_f("crm.lead", "email_from").id,
                                "action": "redact",
                            }
                        ),
                    ],
                }
            )
            lead1 = self.env["crm.lead"].create(
                {
                    "name": "Oportunidad 1",
                    "partner_id": self.partner.id,
                    "email_from": "compras@perfumes-azahar.es",
                    "expected_revenue": 10000.0,
                }
            )
            lead2 = self.env["crm.lead"].create(
                {
                    "name": "Oportunidad 2",
                    "partner_id": self.partner.id,
                    "expected_revenue": 30000.0,
                }
            )
            rows = self.agent_openai._ai_tool_search(
                "crm.lead",
                domain=json.dumps([["id", "in", [lead1.id, lead2.id]]]),
                fields=["name", "partner_id", "email_from", "expected_revenue"],
                order="id asc",
            )
            self._assert_clean_payload(rows)
            self.assertAlmostEqual(
                rows[1]["expected_revenue"] / rows[0]["expected_revenue"], 3.0, places=3
            )
            groups = self.agent_openai._ai_tool_read_group(
                "crm.lead",
                domain=json.dumps([["id", "in", [lead1.id, lead2.id]]]),
                groupby=["partner_id"],
                aggregates=["expected_revenue:sum"],
            )
            self._assert_clean_payload(groups)
            self.assertNotAlmostEqual(groups[0][1], 40000.0, places=0)

        if "sale.order" in self.env:
            self.env["ai.privacy.policy"].create(
                {
                    "name": "Bridge Sale Policy",
                    "model_id": get_m("sale.order"),
                    "mode": "denylist",
                    "rule_ids": [
                        Command.create(
                            {
                                "field_id": get_f("sale.order", "date_order").id,
                                "action": "generalize",
                            }
                        ),
                    ],
                }
            )
            product = self.env["product.product"].create(
                {"name": "Esencia Lavanda", "list_price": 250.0}
            )
            order = self.env["sale.order"].create(
                {
                    "partner_id": self.partner.id,
                    "date_order": "2026-09-18 11:00:00",
                    "note": (
                        "<p>Enviar a Perfumes Azahar S.L. "
                        "con Doña Carmen Echevarría.</p>"
                    ),
                    "order_line": [
                        Command.create(
                            {"product_id": product.id, "product_uom_qty": 2}
                        )
                    ],
                }
            )
            paths = [
                "date_order",
                "note",
                "partner_id.name",
                "partner_id.street",
                "partner_id.city",
            ]
            ctx_json, _ = order._get_ai_context(paths)
            self._assert_clean_payload(ctx_json)
            self.assertIn("2026-09", ctx_json)
            self.assertIn("Sevilla", ctx_json)

            ai_srv = self.env["ir.actions.server"].create(
                {
                    "name": "AI Review Sale Order",
                    "model_id": get_m("sale.order"),
                    "state": "ai",
                    "ai_action_prompt": (
                        '<p>Revisa <span data-ai-field="partner_id.name">C</span> '
                        'y <span data-ai-field="note">Nota</span></p>'
                    ),
                }
            )
            srv_captured = []

            def fake_srv(_svc, **kwargs):
                srv_captured.append(kwargs["body"])
                p_tok = _last_partner_token(kwargs["body"])
                return _openai_msg(f"Pedido de {p_tok} verificado.")

            with patch(REQUEST_PATH, autospec=True, side_effect=fake_srv):
                responses, _ = ai_srv._ai_action_run(order)
            self._assert_clean_payload(srv_captured[0])
            self.assertIn(self.partner_name, responses[0])

    def test_06_embeddings_and_security_invariants(self):
        from odoo.addons.ai.utils.llm_api_service import LLMApiService

        emb_bodies = []

        def fake_emb(_svc, **kwargs):
            emb_bodies.append(kwargs["body"])
            return {
                "object": "list",
                "data": [
                    {"index": 0, "embedding": [0.0] * 1536, "object": "embedding"}
                ],
                "model": "text-embedding-3-small",
                "usage": {},
            }

        with patch(REQUEST_PATH, autospec=True, side_effect=fake_emb):
            LLMApiService(self.env, "openai").get_embedding(
                input=f"Ficha de {self.partner_name} (compras@perfumes-azahar.es)",
                dimensions=1536,
            )
        self._assert_clean_payload(emb_bodies[0])

        with self.assertRaises(AccessError):
            self.agent_openai._ai_tool_search("ir.config_parameter", domain="[]")

        self.env["ir.config_parameter"].sudo().set_param(
            "ai_privacy_guard.models_without_policy", "block"
        )
        try:
            with self.assertRaises(AccessError):
                self.agent_openai._ai_tool_search("utm.source", domain="[]")
        finally:
            self.env["ir.config_parameter"].sudo().set_param(
                "ai_privacy_guard.models_without_policy", "scrub"
            )

        with patch(
            REQUEST_PATH,
            autospec=True,
            side_effect=lambda _svc, **kw: _openai_msg(
                f"OK {_last_partner_token(kw['body'])}"
            ),
        ):
            self.agent_openai.get_direct_response(
                prompt=f"Verifica {self.partner_name}"
            )

        audits = (
            self.env["ai.privacy.audit"]
            .sudo()
            .search([("context_source", "=", "odoo_ai")])
        )
        self.assertTrue(len(audits) >= 2)
        self.assertEqual(set(audits.mapped("operation")), {"sanitize", "restore"})
        audit_blob = json.dumps(
            audits.read(["operation", "model_name", "fields_masked", "session_ref"]),
            ensure_ascii=False,
        )
        for secret in self.SECRETS:
            self.assertNotIn(secret.lower(), audit_blob.lower())

        other_company = self.env["res.company"].create({"name": "Isolated Co"})
        secret_partner = self.env["res.partner"].create(
            {"name": "Ultra Secret Corp", "company_id": other_company.id}
        )
        basic_user = new_test_user(
            self.env, "basic_ai_tester", groups="base.group_user"
        )
        with self.assertRaises(AccessError):
            secret_partner.with_user(basic_user)._ai_serialize_fields_data()

    def test_07_custom_provider_chat_completions_and_tools(self):
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("ai.openai_key", "")
        params.set_param("ai.google_key", "")
        params.set_param("ai_privacy_guard_ai.custom_provider_enabled", "True")
        params.set_param(
            "ai_privacy_guard_ai.custom_provider_url",
            "https://openrouter.ai/api/v1",
        )
        params.set_param(
            "ai_privacy_guard_ai.custom_provider_model",
            "anthropic/claude-sonnet-4-5",
        )
        params.set_param("ai_privacy_guard_ai.custom_provider_api_key", "sk-or-test")
        params.set_param(
            "ai_privacy_guard_ai.custom_provider_api_mode", "chat_completions"
        )

        tool_action = self.env["ir.actions.server"].create(
            {
                "name": "Custom Provider Search Tool",
                "model_id": self.env["ir.model"]._get_id("ai.agent"),
                "state": "code",
                "use_in_ai": True,
                "ai_tool_description": "Search contacts by domain",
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
                    "fields=['name', 'vat', 'city'])"
                ),
            }
        )
        topic = self.env["ai.topic"].create(
            {
                "name": "Custom Provider Topic",
                "tool_ids": [Command.set([tool_action.id])],
            }
        )
        self.agent_gemini.topic_ids = [Command.set([topic.id])]

        calls = []

        def fake_custom(_svc, **kwargs):
            calls.append(kwargs)
            p_tok = _last_partner_token(kwargs["body"])
            if len(calls) == 1:
                return _chat_tool_call(
                    f"action_{tool_action.id}",
                    "call_or_1",
                    {"domain": json.dumps([["name", "=", p_tok]])},
                )
            return _chat_msg(f"Claude confirma que {p_tok} está en Sevilla.")

        with patch(REQUEST_PATH, autospec=True, side_effect=fake_custom):
            replies = self.agent_gemini.get_direct_response(
                prompt=f"Busca la ciudad de {self.partner_name}"
            )

        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertEqual(call["base_url"], "https://openrouter.ai/api/v1")
            self.assertEqual(call["endpoint"], "/chat/completions")
            self.assertEqual(call["headers"]["Authorization"], "Bearer sk-or-test")
            self.assertEqual(call["body"]["model"], "anthropic/claude-sonnet-4-5")
            self._assert_clean_payload(call["body"])

        roles_turn2 = [m["role"] for m in calls[1]["body"]["messages"]]
        self.assertEqual(roles_turn2[-2:], ["assistant", "tool"])
        self.assertIn("[REDACTED]", calls[1]["body"]["messages"][-1]["content"])
        self.assertIn(self.partner_name, replies[0])

    def test_08_custom_provider_responses_schema_and_validation(self):
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("ai.openai_key", "")
        params.set_param("ai.google_key", "")
        params.set_param("ai_privacy_guard_ai.custom_provider_enabled", "True")
        params.set_param(
            "ai_privacy_guard_ai.custom_provider_url",
            "http://localhost:11434/v1",
        )
        params.set_param("ai_privacy_guard_ai.custom_provider_model", "llama3.3")
        params.set_param("ai_privacy_guard_ai.custom_provider_api_key", "")
        params.set_param(
            "ai_privacy_guard_ai.custom_provider_api_mode", "chat_completions"
        )

        if "ai_fields" in self.env["ir.module.module"]._installed():
            from odoo.addons.ai_fields.tools import get_ai_value

            captured = []

            def fake_schema(_svc, **kwargs):
                captured.append(kwargs)
                p_tok = _last_partner_token(kwargs["body"])
                return _chat_msg(
                    json.dumps(
                        {
                            "value": f"Ollama resume a {p_tok}.",
                            "could_not_resolve": False,
                            "unresolved_cause": None,
                        }
                    )
                )

            with patch(REQUEST_PATH, autospec=True, side_effect=fake_schema):
                val = get_ai_value(
                    self.partner,
                    "char",
                    "Resume {{name}} y {{vat}}",
                    ["name", "vat"],
                    {},
                )
            self.assertEqual(captured[0]["base_url"], "http://localhost:11434/v1")
            self.assertNotIn("Authorization", captured[0]["headers"])
            self.assertEqual(
                captured[0]["body"]["response_format"]["type"], "json_schema"
            )
            self._assert_clean_payload(captured[0]["body"])
            self.assertEqual(val, f"Ollama resume a {self.partner_name}.")

        params.set_param("ai_privacy_guard_ai.custom_provider_api_mode", "responses")
        resp_calls = []

        def fake_responses(svc, **kwargs):
            resp_calls.append({"base_url": svc.base_url, **kwargs})
            p_tok = _last_partner_token(kwargs["body"])
            return _openai_msg(f"Responses API: {p_tok}.")

        with patch(REQUEST_PATH, autospec=True, side_effect=fake_responses):
            out = self.agent_openai.get_direct_response(
                prompt=f"Prueba responses con {self.partner_name}"
            )
        self.assertEqual(resp_calls[0]["base_url"], "http://localhost:11434/v1")
        self.assertEqual(resp_calls[0]["endpoint"], "/responses")
        self.assertEqual(resp_calls[0]["body"]["model"], "llama3.3")
        self._assert_clean_payload(resp_calls[0]["body"])
        self.assertIn(self.partner_name, out[0])

        with self.assertRaises(ValidationError):
            self.env["res.config.settings"].create(
                {"ai_privacy_odoo_ai_custom_url": "ftp://invalid-provider"}
            )
        with self.assertRaises(ValidationError):
            self.env["res.config.settings"].create(
                {"ai_privacy_odoo_ai_custom_timeout": 0}
            )

    def test_09_multiple_custom_models_in_ai_agent_selection(self):
        params = self.env["ir.config_parameter"].sudo()
        params.set_param("ai.openai_key", "")
        params.set_param("ai.google_key", "")
        params.set_param("ai_privacy_guard_ai.custom_provider_enabled", "False")

        CustomModel = self.env["ai.privacy.llm.model"]
        groq_m = CustomModel.create(
            {
                "name": "Groq - Llama 3.3",
                "base_url": "https://api.groq.com/openai/v1",
                "model_name": "llama-3.3-70b-versatile",
                "api_key": "gsk-test-1",
            }
        )
        or_m = CustomModel.create(
            {
                "name": "OpenRouter - Claude",
                "base_url": "https://openrouter.ai/api/v1",
                "model_name": "anthropic/claude-sonnet-4-5",
                "api_key": "sk-or-test-2",
            }
        )

        sel_keys = dict(
            self.env["ai.agent"].fields_get(["llm_model"])["llm_model"]["selection"]
        )
        self.assertIn(f"custom:{groq_m.id}", sel_keys)
        self.assertIn(f"custom:{or_m.id}", sel_keys)

        agent_groq = self.env["ai.agent"].create(
            {
                "name": "Groq Agent",
                "llm_model": f"custom:{groq_m.id}",
                "response_style": "balanced",
            }
        )
        agent_or = self.env["ai.agent"].create(
            {
                "name": "OpenRouter Agent",
                "llm_model": f"custom:{or_m.id}",
                "response_style": "balanced",
            }
        )

        calls = []

        def fake_multi(_svc, **kwargs):
            calls.append(kwargs)
            p_tok = _last_partner_token(kwargs["body"])
            return _chat_msg(f"OK para {p_tok}.")

        with patch(REQUEST_PATH, autospec=True, side_effect=fake_multi):
            r1 = agent_groq.get_direct_response(prompt=f"Hola {self.partner_name}")
            r2 = agent_or.get_direct_response(prompt=f"Hola {self.partner_name}")

        self.assertEqual(calls[0]["base_url"], "https://api.groq.com/openai/v1")
        self.assertEqual(calls[0]["body"]["model"], "llama-3.3-70b-versatile")
        self.assertEqual(calls[0]["headers"]["Authorization"], "Bearer gsk-test-1")
        self.assertEqual(calls[1]["base_url"], "https://openrouter.ai/api/v1")
        self.assertEqual(calls[1]["body"]["model"], "anthropic/claude-sonnet-4-5")
        self.assertEqual(calls[1]["headers"]["Authorization"], "Bearer sk-or-test-2")
        for c in calls:
            self._assert_clean_payload(c["body"])
        self.assertIn(self.partner_name, r1[0])
        self.assertIn(self.partner_name, r2[0])

        with patch(REQUEST_PATH, autospec=True, return_value=_chat_msg("OK")):
            notif = groq_m.action_test_connection()
        self.assertEqual(notif["params"]["type"], "success")

        with self.assertRaises(ValidationError):
            CustomModel.create(
                {
                    "name": "Bad URL",
                    "base_url": "ftp://bad",
                    "model_name": "x",
                }
            )

    def test_10_custom_models_multicompany_default_and_embeddings(self):
        from odoo.addons.ai.utils.llm_api_service import LLMApiService

        params = self.env["ir.config_parameter"].sudo()
        params.set_param("ai.openai_key", "sk-native-embed-key")
        params.set_param("ai_privacy_guard_ai.custom_provider_enabled", "False")

        company_a = self.env.company
        company_b = self.env["res.company"].create({"name": "Branch B Co"})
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
                "name": "CoA With Embeddings",
                "company_id": company_a.id,
                "base_url": "https://api.groq.com/openai/v1",
                "model_name": "openai/gpt-oss-120b",
                "api_key": "gsk-a2",
                "is_default": True,
                "use_for_embeddings": True,
                "embedding_url": "http://embed-host:11434/v1",
                "embedding_model": "nomic-embed-text",
                "embedding_api_key": "emb-secret",
            }
        )

        # Single default per company: m_a1 unset, m_a2 & m_b1 stay default
        self.assertFalse(m_a1.is_default)
        self.assertTrue(m_a2.is_default)
        self.assertTrue(m_b1.is_default)

        # Multi-company selection isolation
        sel_a = dict(
            self.env["ai.agent"]
            .with_company(company_a)
            .fields_get(["llm_model"])["llm_model"]["selection"]
        )
        self.assertIn(f"custom:{m_a2.id}", sel_a)
        self.assertNotIn(f"custom:{m_b1.id}", sel_a)

        # Cross-company invocation blocked
        user_a = new_test_user(
            self.env,
            "user_co_a_llm",
            groups="base.group_user",
            company_id=company_a.id,
            company_ids=[Command.set([company_a.id])],
        )
        from odoo.addons.ai_privacy_guard_ai.tools.custom_provider import (
            resolve_custom_provider_config,
        )

        with self.assertRaises(AccessError):
            resolve_custom_provider_config(
                self.env(user=user_a), f"custom:{m_b1.id}"
            )

        # Dedicated embeddings endpoint when use_for_embeddings=True
        emb_calls = []

        def fake_emb(svc, **kwargs):
            emb_calls.append(
                {"base_url": kwargs.get("base_url") or svc.base_url, **kwargs}
            )
            return {
                "object": "list",
                "data": [{"index": 0, "embedding": [0.1] * 8, "object": "embedding"}],
                "model": kwargs["body"]["model"],
                "usage": {},
            }

        with patch(REQUEST_PATH, autospec=True, side_effect=fake_emb):
            LLMApiService(self.env, "openai").get_embedding(
                input=f"Docs de {self.partner_name}", dimensions=8
            )
        self.assertEqual(emb_calls[0]["base_url"], "http://embed-host:11434/v1")
        self.assertEqual(emb_calls[0]["body"]["model"], "nomic-embed-text")
        self.assertEqual(emb_calls[0]["headers"]["Authorization"], "Bearer emb-secret")
        self._assert_clean_payload(emb_calls[0]["body"])

        # Chat-only default (use_for_embeddings=False) falls back to native OpenAI key
        m_a1.is_default = True
        self.assertFalse(m_a2.is_default)
        emb_calls.clear()
        with patch(REQUEST_PATH, autospec=True, side_effect=fake_emb):
            LLMApiService(self.env, "openai").get_embedding(
                input=f"Docs de {self.partner_name}", dimensions=8
            )
        self.assertEqual(emb_calls[0]["base_url"], "https://api.openai.com/v1")
        self.assertEqual(
            emb_calls[0]["headers"]["Authorization"], "Bearer sk-native-embed-key"
        )
        self._assert_clean_payload(emb_calls[0]["body"])
