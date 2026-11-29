# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Words that refer to people without saying who they are.

Models often take them for names. An entity is only discarded when it has no other
word, so that no name can go unnoticed ("the customer Rosa" is still an entity).
"""

import re

from odoo.addons.ai_privacy_guard.tools.folding import fold

WORD_RE = re.compile(r"\w+")
GENERIC_PEOPLE = frozenset(
    """
    a al algun alguna alguien aquel aquella con cual cuales de del e el ella ellas
    ellos en esa ese esta estas este estos la las le les lo los me mi mis nadie
    nos nosotros nuestra nuestro o otra otro para por que quien quienes se su sus
    tu tus un una unas unos usted ustedes y yo

    abogada abogado clienta clientas cliente clientes comercial companera
    companero contable contacto contactos director directora duena dueno
    empleada empleado empleados empresa encargada encargado gerente hermana
    hermano hija hijo hombre jefa jefe madre marido mujer padre persona personas
    proveedor proveedora proveedores responsable secretaria senor senora socia
    socio tecnica tecnico trabajador trabajadora usuaria usuario usuarios
    vendedor vendedora

    an and are at by does for he her hers him his i in is it its my of on or our
    she that the their them they this those to us we what which who whom whose
    with you your

    boss client clients colleague company contact contacts customer customers
    daughter employee employees father husband manager man mother owner people
    person salesperson sister son someone supplier suppliers technician user
    users vendor wife woman worker
    """.split()
)


def is_generic(text):
    """Return whether a text says nothing about who a person is."""
    words = WORD_RE.findall(fold(text))
    return bool(words) and GENERIC_PEOPLE.issuperset(words)
