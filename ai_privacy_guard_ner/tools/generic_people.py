# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Words that refer to people without saying who they are.

Models often take them, or include them in names. They are removed from the ends of
an entity, so that no name can go unnoticed ("the customer Rosa" is still "Rosa").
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

    arquitecta arquitecto asesor asesora autonomo autonoma auxiliar baja caja
    camarera camarero candidata candidato casa chofer cita conductor conductora
    conductores contrato copia correo cunada cunado curso dato datos dentista
    dependienta dependiente direccion dni doctor doctora duenos envio equipo esposa
    esposo expediente factura familia ficha firma firmado gestor gestora
    historia impago ingeniera ingeniero inquilina inquilino instalador instaladora
    jefes llamada llamadas medico mecanico modista monitor monitora nif nombre
    nota novia novio obra operaria operario paciente pacientes padres
    parcela pareja pedido peluquera personal perito portero prima primo
    profesor profesora profesores recepcion recepcionista reclamacion reembolso
    repartidor repartidora representante residente residentes sobrina sobrino
    soporte suegra suegro taller tecnicos telefono tia tienda tio titular titulares
    trabajadores transportista vecina vecino vecinos visita visitas
    almacen administracion comerciales contabilidad compras departamento gerencia
    oficina presupuesto solicita ventas

    asunto buenas buenos dias entrevistador entrevistadora equipo estimada
    estimado firmante gracias hola llamante odoo para propietaria propietario
    querida querido reunion saludo saludos tardes whatsapp
    agent dear department driver finance hello hi regards sales shipping support
    team

    an and are at by does for he her hers him his i in is it its my of on or our
    she that the their them they this those to us we what which who whom whose
    with you your

    boss client clients colleague company contact contacts customer customers
    daughter employee employees father husband manager man mother owner people
    person salesperson sister son someone supplier suppliers technician user
    users vendor wife woman worker
    """.split()
)


def _starts_name(words):
    """Return whether a short word is part of a name ("Le Thi", "Su Wang")."""
    return len(words[0][0]) <= 3 and words[0][0].istitle() and words[1][0].istitle()


def trim_generic(text, start, end):
    """Return an entity without the generic words at its ends.

    It is empty if there are no others: it says nothing about who a person is.
    """
    words = list(WORD_RE.finditer(text, start, end))
    if all(fold(word[0]) in GENERIC_PEOPLE for word in words):
        return start, start
    while fold(words[0][0]) in GENERIC_PEOPLE and not _starts_name(words):
        del words[0]
    # Some are surnames too, but then they are capitalized.
    while fold(words[-1][0]) in GENERIC_PEOPLE:
        if words[-1][0].istitle():
            break
        del words[-1]
    return words[0].start(), words[-1].end()
