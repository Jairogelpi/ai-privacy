# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

import time
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..tools.context_entities import detect_in_context
from ..tools.entities import detect_identifiers, detect_names, extend_name
from ..tools.text_scrubber import is_typo
from ..tools.token_vault import _position, _suffix


@tagged("post_install", "-at_install")
class TestAiPrivacyDetection(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param(
            "ai_privacy_guard.models_without_policy", "block"
        )
        cls.Engine = cls.env["ai.privacy.engine"]
        cls.Policy = cls.env["ai.privacy.policy"]
        cls.Partner = cls.env["res.partner"]
        cls.Policy.search([]).active = False
        cls.name_field = cls.env["ir.model.fields"]._get("res.partner", "name")
        cls.policy = cls.Policy.create(
            {
                "name": "Contacts",
                "model_id": cls.env["ir.model"]._get_id("res.partner"),
                "rule_ids": [
                    Command.create(
                        {"field_id": cls.name_field.id, "action": "pseudonymize"}
                    )
                ],
            }
        )

    def _comment(self, partner, comment):
        """Return the sanitized comment, checking that it restores exactly."""
        partner.comment = comment
        result = self.Engine.sanitize_records(partner, ["comment"])
        outbound = result["records"][0]["comment"]
        self.assertEqual(
            self.Engine.restore_response(outbound, result["session_key"]), comment
        )
        return outbound

    def _comment_outbound(self, partner, comment):
        partner.comment = comment
        return self.Engine.sanitize_records(partner, ["comment"])["records"][0][
            "comment"
        ]

    def test_identifiers_of_spain(self):
        for text, kind in (
            ("12.345.678-Z", "VAT"),
            ("12345678 Z", "VAT"),
            ("28/1234567/42", "SSN"),
            ("281234567840", "SSN"),
            ("4304BGS", "PLATE"),
            ("0812 CXG", "PLATE"),
            ("M-1234-AB", "PLATE"),
            ("88.14.203.77", "IP"),
        ):
            with self.subTest(text=text):
                found = list(detect_identifiers(f"y {text}, y"))
                self.assertIn((2, 2 + len(text), kind), found)
        for text, expected in (
            ("IBAN ES9121000418450200051332 sigue pendiente", (5, 29)),
            ("IBAN ES91 2100 0418 4502 0005 1332 y no", (5, 34)),
            ("pago 4111 1111 1111 1111 04 28", (5, 24)),
            ("pedido 12 4111-1111-1111-1111", (10, 29)),
        ):
            with self.subTest(text=text):
                found = [span[:2] for span in detect_identifiers(text)]
                self.assertIn(expected, found)
        year = date.today().year
        for text, expected in (
            (f"04-08-{year - 40}", True),
            (f"{year - 40}-08-04", True),
            (f"04/08/{year - 1}", False),
            (f"04/08/{year - 200}", False),
        ):
            with self.subTest(text=text):
                kinds = [kind for _start, _end, kind in detect_identifiers(text)]
                self.assertEqual("BIRTH_DATE" in kinds, expected)
        found = list(detect_identifiers("matrícula 4304bgs"))
        self.assertEqual(found, [(10, 17, "PLATE")])
        for text in (
            "12.345.678-A",
            "1500 RPM, 2000 KWH",
            "1500 pts",
            "28/1234567/43",
            "version 4.2.1",
            "1.2.3.4.5",
            "999.1.1.1",
        ):
            with self.subTest(text=text):
                self.assertFalse(list(detect_identifiers(text)))

    def _in_context(self, text):
        return [(kind, text[start:end]) for start, end, kind in detect_in_context(text)]

    def test_credentials(self):
        for text, expected in (
            ("Contraseña del wifi de la oficina: Tortuga#77.", "Tortuga#77"),
            ("clave Barrilete_9, gracias", "Barrilete_9"),
            ("PASSWORD TEMPORAL Verano2026*", "Verano2026*"),
            ("Código del portal 4471B.", "4471B"),
            ("my password is sunflower", "sunflower"),
            ("Password:\nhunter22", "hunter22"),
            ("contraseña: caracola", "caracola"),
            ("PIN 4821", "4821"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self._in_context(text), [("PASSWORD", expected)])
        self.assertEqual(
            self._in_context("usuario: mgarrido_82"), [("USERNAME", "mgarrido_82")]
        )
        for text in (
            "La clave del negocio es vender",
            "ha olvidado la contraseña para entrar",
            "Contraseña caducada\nPedido 123456",
            "el usuario no puede entrar",
            "compass 1234",
        ):
            with self.subTest(text=text):
                self.assertFalse(self._in_context(text))

    def test_health(self):
        for text, expected in (
            ("está embarazada de 5 meses, no puede", "embarazada de 5 meses"),
            ("le dio un ataque de pánico.", "ataque de pánico"),
            ("toma Sintrom", "Sintrom"),
            ("por su embarazo", "embarazo"),
            ("tiene una fractura de muñeca", "fractura de muñeca"),
            ("alergia: frutos secos", "alergia: frutos"),
            ("alérgica a la penicilina", "alérgica a la penicilina"),
            ("operado de la rodilla izquierda", "operado de la rodilla izquierda"),
            ("discapacidad del 33%", "discapacidad del 33%"),
            ("padece fotofobia leve", "padece fotofobia leve"),
            ("she is pregnant", "pregnant"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self._in_context(text), [("HEALTH", expected)])
        for text in (
            "academia gratis por la pandemia",
            "la factura de la operación de venta",
            "problemas de stock y rotura de cristales",
            "cable de alta tensión",
            "la baja del contrato",
        ):
            with self.subTest(text=text):
                self.assertFalse(self._in_context(text))

    def test_announced_names(self):
        for text, expected in (
            ("la señora Wang quiere", "Wang"),
            ("soy Zuriñe, la de siempre", "Zuriñe"),
            ("preguntar por la Trini", "Trini"),
            ("Un saludo,\nOlmo", "Olmo"),
        ):
            with self.subTest(text=text):
                found = [text[start:end] for start, end, _k in detect_names(text)]
                self.assertEqual(found, [expected])
        self.assertFalse(list(detect_names("Gracias\nPedido Urgente de sillas")))

    def test_detected_name_is_found_everywhere(self):
        partner = self.Partner.create({"name": "Acme"})
        outbound = self._comment(
            partner, "Don Violeto Prado llamó. Gracias Violeto. Firma: v.prado@x.test"
        )
        self.assertEqual(
            outbound,
            "Don [PERSON_01] llamó. Gracias [PERSON_01_B]. Firma: [EMAIL_01]",
        )

    def test_detected_name_of_a_known_contact(self):
        self.Partner.create({"name": "Juan Gilabert"})
        partner = self.Partner.create({"name": "Acme"})
        outbound = self._comment(partner, "Don Juan Gilabert. Luego Juan")
        self.assertEqual(outbound, "Don [NAME_02]. Luego [NAME_02_B]")

    def test_partly_detected_name(self):
        text = "Ana Xolotl de la Huitz, pedir"
        for start, end in ((0, 3), (0, 6), (4, 7)):
            first, last = extend_name(text, start, end)
            self.assertEqual(text[first:last], text[start:22].lstrip())
        for text, expected in (
            ("ana xolotl", "ana"),
            ("ANA PIDE", "ANA"),
            ("Ana. Pide", "Ana"),
            ("Ana\nPide", "Ana"),
            ("Ana SL", "Ana"),
            ("Ana Empresa", "Ana"),
        ):
            with self.subTest(text=text):
                self.assertEqual(text[slice(*extend_name(text, 0, 3))], expected)

    def test_hostile_context_is_fast(self):
        for text in (
            "clave " * 5000,
            "alergia a " * 5000,
            "password: " + "a" * 50000,
            "x" * 50000 + "itis",
            "1" * 50000,
            "Ana " * 10000,
        ):
            started = time.monotonic()
            list(detect_in_context(text))
            list(detect_identifiers(text))
            list(detect_names(text))
            extend_name(text, 0, 3)
            self.assertLess(time.monotonic() - started, 2, text[:20])

    # -- Homonyms -----------------------------------------------------------

    def test_homonym_resolved_by_context(self):
        self.Partner.create({"name": "Juan Gilabert"})
        partner = self.Partner.create({"name": "Juan Gilabert"})
        self.assertEqual(self._comment(partner, "Call Juan Gilabert"), "Call [NAME_01]")

    def test_homonym_closest_context_wins(self):
        parent = self.Partner.create({"name": "Juan Gilabert"})
        partner = self.Partner.create({"name": "Juan Gilabert", "parent_id": parent.id})
        self.assertEqual(self._comment(partner, "Call Juan Gilabert"), "Call [NAME_01]")

    def test_homonym_outside_the_session(self):
        partner = self.Partner.create({"name": "Juan Gilabert"})
        key = self.Engine.sanitize_records(partner, ["name"])["session_key"]
        self.Partner.create({"name": "Juan Gilabert"})
        self.assertEqual(
            self.Engine.sanitize_text("Call Juan Gilabert", key), "Call [NAME_01]"
        )

    def test_unresolved_homonym_claims_nobody(self):
        homonyms = self.Partner.create([{"name": "Juan Gilabert"}] * 2)
        other = self.Partner.create({"name": "Zoe"})
        first = self.Engine.sanitize_records(homonyms, ["name"])
        tokens = [row["name"] for row in first["records"]]
        other.comment = "Call Juan Gilabert"
        result = self.Engine.sanitize_records(
            other, ["comment"], session_key=first["session_key"]
        )
        outbound = result["records"][0]["comment"]
        self.assertRegex(outbound, r"^Call \[NAME_\d+\]$")
        self.assertNotIn(outbound.split()[1], tokens)
        self.assertEqual(
            self.Engine.restore_response(outbound, first["session_key"]),
            "Call Juan Gilabert",
        )

    # -- Ways of writing a name -----------------------------------------------

    def test_partial_name_typo_and_nickname(self):
        partner = self.Partner.create({"name": "Francisco Zubizarreta"})
        cases = {
            "Call Zubizarreta": "Call [NAME_01_B]",
            "call zubizarreta": "call [NAME_01_B]",
            "Call Zubizareta": "Call [NAME_01_B]",
            "Call Zubizarerta": "Call [NAME_01_B]",
            "Call Paco": "Call [NAME_01_B]",
            "Call Paco Zubizarreta": "Call [NAME_01_B]",
            "Call Francisco, or Paco": "Call [NAME_01_B], or [NAME_01_C]",
        }
        for comment, expected in cases.items():
            with self.subTest(comment=comment):
                self.assertEqual(self._comment(partner, comment), expected)

    def test_generic_words_are_kept(self):
        partner = self.Partner.create({"name": "Grupo Zubizarreta Servicios SL"})
        comment = "Los servicios del grupo"
        self.assertEqual(self._comment(partner, comment), comment)

    def test_part_of_a_redacted_name(self):
        self.policy.rule_ids.action = "redact"
        partner = self.Partner.create(
            {"name": "Francisco Zubizarreta", "comment": "Call Zubizarreta"}
        )
        result = self.Engine.sanitize_records(partner, ["comment"])
        self.assertEqual(result["records"][0]["comment"], "Call [REDACTED]")

    def test_extended_detection_is_optional(self):
        self.policy.extended_detection = False
        partner = self.Partner.create({"name": "Francisco Zubizarreta"})
        comment = "Call Paco or pepe@mail.test"
        self.assertEqual(self._comment(partner, comment), comment)

    # -- Third parties --------------------------------------------------------

    def test_mentioned_contact(self):
        self.Partner.create({"name": "Zoltan Kowalczyk"})
        partner = self.Partner.create({"name": "Acme"})
        self.assertEqual(
            self._comment(partner, "Zoltan Kowalczyk called"), "[NAME_02] called"
        )

    def test_unreadable_contact_is_not_an_oracle(self):
        """Scrubbing must not confirm data that the user cannot read."""
        self.env["ai.privacy.rule"].create(
            {
                "policy_id": self.policy.id,
                "field_id": self.env["ir.model.fields"]._get("res.partner", "ref").id,
                "action": "redact",
            }
        )
        company = self.env["res.company"].create({"name": "Other"})
        self.Partner.create(
            {"name": "Zoltan Kowalczyk", "ref": "QX-REF", "company_id": company.id}
        )
        text = "Zoltan Kowalczyk QX-REF"
        for login, group, expected in (
            ("aipg_portal", "base.group_portal", text),
            ("aipg_internal", "base.group_user", "[NAME_02] QX-REF"),
        ):
            user = new_test_user(self.env, login, groups=group, name="Acme")
            engine = self.Engine.with_user(user)
            key = engine.sanitize("res.partner", user.partner_id.ids, ["name"])[
                "session_key"
            ]
            with self.subTest(login=login):
                self.assertEqual(engine.sanitize_text(text, key), expected)

    def test_readable_contact_is_fully_scrubbed(self):
        self.env["ai.privacy.rule"].create(
            {
                "policy_id": self.policy.id,
                "field_id": self.env["ir.model.fields"]._get("res.partner", "ref").id,
                "action": "redact",
            }
        )
        self.Partner.create({"name": "Zoltan Kowalczyk", "ref": "QX-REF"})
        partner = self.Partner.create({"name": "Acme"})
        self.assertEqual(
            self._comment_outbound(partner, "Zoltan Kowalczyk QX-REF"),
            "[NAME_02] [REDACTED]",
        )

    def test_mentioned_contact_as_written(self):
        self.Partner.create({"name": "Zoltán Kowalczyk"})
        partner = self.Partner.create({"name": "Acme"})
        for comment in (
            "ZOLTAN KOWALCZYK llama",
            "zoltán kowalczyk llama",
            "Zoltan\N{NO-BREAK SPACE}Kowalczyk llama",
            "Kowalczyk, Zoltan llama",
            "Nota De Ayer Con El Gran Cliente Zoltan Kowalczyk",
        ):
            with self.subTest(comment=comment):
                outbound = self._comment_outbound(partner, comment)
                self.assertIn("[NAME_02", outbound)
                self.assertNotIn("kowalczyk", outbound.lower())
                self.assertNotIn("zolt", outbound.lower())

    def test_names_in_titles(self):
        partner = self.Partner.create({"name": "Acme"})
        for comment, names in (
            ("Nota De Ayer Con Juan Perez Wakabayashi", ("Juan", "Waka")),
            ("Juan Perez Llama A Marta Quintanilla Hoy", ("Marta", "Quint")),
            (
                "Juan Uno Dos Tres Marta Quintanilla Wakabayashi",
                ("Juan", "Marta", "Quint", "Waka"),
            ),
            ("Juan\N{NO-BREAK SPACE}Quintanilla", ("Juan", "Quint")),
        ):
            with self.subTest(comment=comment):
                outbound = self._comment_outbound(partner, comment)
                for name in names:
                    self.assertNotIn(name, outbound)

    def test_name_in_title_is_limited(self):
        outbound = self._comment_outbound(
            self.Partner.create({"name": "Acme"}),
            "Juan Uno Dos Tres Cuatro Cinco Seis Siete",
        )
        self.assertEqual(outbound, "[PERSON_01] Seis Siete")

    def test_unregistered_people(self):
        partner = self.Partner.create({"name": "Acme"})
        cases = {
            "Lo lleva Marta Quintanilla de la Fuente hoy": "Lo lleva [PERSON_01] hoy",
            "Call Mr. Xyzzy": "Call Mr. [PERSON_01]",
            "Sra. Wakabayashi, see": "Sra. [PERSON_01], see",
            "Write to a.b@mail.test!": "Write to [EMAIL_01]!",
            "Tel 612 345 678.": "Tel [PHONE_01].",
            "Tel +44 20 7946 0958": "Tel [PHONE_01]",
            "Tel (212) 555-0123": "Tel [PHONE_01]",
            "Tel 212-555-0123": "Tel [PHONE_01]",
            "NIF 12345678Z": "NIF [VAT_01]",
            "CIF A58818501": "CIF [VAT_01]",
            "IBAN ES91 2100 0418 4502 0005 1332": "IBAN [IBAN_01]",
            "Card 4111 1111 1111 1111": "Card [CARD_01]",
        }
        for comment, expected in cases.items():
            with self.subTest(comment=comment):
                self.assertEqual(self._comment(partner, comment), expected)

    def test_ordinary_text_is_kept(self):
        partner = self.Partner.create({"name": "Acme"})
        for comment in (
            "Pedido 12345678 entregado el 2026-11-29 a las 10:30",
            "Importe 1.234.567,89 euros. Ref S00042, lote 12345678A",
            "Enviar a Madrid el Lunes. Factura INV/2026/00042",
        ):
            with self.subTest(comment=comment):
                self.assertEqual(self._comment(partner, comment), comment)

    def test_text_helper_detects_too(self):
        session_key = self.Engine.sanitize_records(
            self.Partner.create({"name": "Francisco Zubizarreta"}), ["name"]
        )["session_key"]
        text = "Paco and a.b@mail.test"
        outbound = self.Engine.sanitize_text(text, session_key)
        self.assertEqual(outbound, "[NAME_01_B] and [EMAIL_01]")
        self.assertEqual(self.Engine.restore_response(outbound, session_key), text)

    def test_hostile_text_is_fast(self):
        # Quadratic algorithms would take minutes.
        for pattern in ("A", "a.", "a@b-", "Ab ", "1 ", "a@", "+34", "AA00 "):
            text = pattern * (200000 // len(pattern))
            with self.subTest(pattern=pattern):
                start = time.process_time()
                list(detect_identifiers(text))
                list(detect_names(text))
                self.assertLess(time.process_time() - start, 5)

    def test_text_with_many_matches_is_fast(self):
        partner = self.Partner.create({"name": "Francisco Zubizarreta"})
        text = " ".join(f"Zubizarreta a{i}@mail.test" for i in range(8000))
        start = time.process_time()
        self._comment(partner, text)
        self.assertLess(time.process_time() - start, 20)

    # -- Dictionary -----------------------------------------------------------

    def test_terms(self):
        partner = self.Partner.create({"name": "Francisco Zubizarreta"})
        self.env["ai.privacy.term"].create(
            [
                {"name": "El Jefazo", "partner_id": partner.id},
                {"name": "Proyecto Fénix"},
            ]
        )
        partner.comment = "el jefazo lleva el proyecto fenix"
        result = self.Engine.sanitize_records(partner, ["comment"])
        self.assertEqual(
            result["records"][0]["comment"], "[NAME_01_B] lleva el [REDACTED]"
        )

    def test_terms_of_another_company(self):
        other = self.env["res.company"].create({"name": "Other"})
        self.env["ai.privacy.term"].create(
            {"name": "Proyecto Fénix", "company_id": other.id}
        )
        partner = self.Partner.create({"name": "Acme"})
        comment = "El proyecto fénix"
        self.assertEqual(self._comment(partner, comment), comment)

    def test_terms_of_the_company_of_the_record(self):
        """Switching company must not leave out the terms of the record's."""
        other = self.env["res.company"].create({"name": "Other"})
        self.env["ai.privacy.term"].create(
            {"name": "Proyecto Fénix", "company_id": other.id}
        )
        partner = self.Partner.create({"name": "Acme", "company_id": other.id})
        self.assertEqual(
            self._comment_outbound(partner, "El proyecto fénix"), "El [REDACTED]"
        )

    def test_term_and_contact_of_different_companies(self):
        other = self.env["res.company"].create({"name": "Other"})
        partner = self.Partner.create({"name": "Acme", "company_id": other.id})
        with self.assertRaises(UserError):
            self.env["ai.privacy.term"].create(
                {
                    "name": "El Jefazo",
                    "partner_id": partner.id,
                    "company_id": self.env.company.id,
                }
            )

    def test_short_term_rejected(self):
        with self.assertRaises(ValidationError):
            self.env["ai.privacy.term"].create({"name": "ab"})

    # -- Models without policy --------------------------------------------------

    def test_model_without_policy_is_refused(self):
        country = self.env.ref("base.es")
        with self.assertRaises(AccessError):
            self.Engine.sanitize_records(country, ["name"])
        self.env["ir.config_parameter"].sudo().set_param(
            "ai_privacy_guard.models_without_policy", "scrub"
        )
        row = self.Engine.sanitize_records(country, ["code"])["records"][0]
        self.assertEqual(row["code"], "ES")

    def test_label_without_policy(self):
        tag = self.env["res.partner.category"].create({"name": "VIP"})
        partner = self.Partner.create(
            {
                "name": "Acme",
                "category_id": [Command.set(tag.ids)],
                "country_id": self.env.ref("base.es").id,
            }
        )
        row = self.Engine.sanitize_records(partner, ["category_id", "country_id"])[
            "records"
        ][0]
        self.assertEqual(row["category_id"], [{"id": tag.id}])
        # Reference data is not personal.
        self.assertIn("display_name", row["country_id"])

    # -- Explicit label -----------------------------------------------------------

    def test_allow_label(self):
        field = self.env["ir.model.fields"]._get("res.partner", "parent_id")
        parent = self.Partner.create({"name": "Zubizarreta SL", "is_company": True})
        child = self.Partner.create({"name": "Juana", "parent_id": parent.id})
        rule = self.env["ai.privacy.rule"].create(
            {"policy_id": self.policy.id, "field_id": field.id, "action": "allow"}
        )
        for action, hidden in (("allow", True), ("allow_label", False)):
            rule.action = action
            row = self.Engine.sanitize_records(child, ["parent_id"])["records"][0]
            label = row["parent_id"]["display_name"]
            self.assertEqual(label != "Zubizarreta SL", hidden)

    def test_allow_label_only_on_relations(self):
        with self.assertRaises(ValidationError):
            self.policy.rule_ids.action = "allow_label"

    # -- Helpers --------------------------------------------------------------------

    def test_variant_suffixes(self):
        for position in (0, 1, 25, 26, 27, 700, 702):
            self.assertEqual(_position(_suffix(position)), position)
        self.assertEqual(_suffix(26), "AA")

    def test_is_typo(self):
        for word, other, expected in (
            ("martinez", "martines", True),
            ("martinez", "martinz", True),
            ("martinez", "matrinez", True),
            ("martinez", "martinez", False),
            ("martinez", "matrines", False),
            ("martinez", "ramirez", False),
        ):
            with self.subTest(word=word, other=other):
                self.assertEqual(is_typo(word, other), expected)
