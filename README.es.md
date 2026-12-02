# AI Privacy Guard para Odoo 19

**Usa cualquier IA con los datos de Odoo sin darle los datos personales de tus clientes.**
El proveedor solo ve etiquetas; el usuario lee la respuesta con los nombres reales.

🇬🇧 [Read it in English](README.md)

![Pregunta respondida con los nombres reales; la IA solo recibió etiquetas](docs/images/ask.png)

## Cómo funciona

1. Las **políticas** dicen qué hacer con cada campo: permitir, bloquear, ocultar,
   seudonimizar, escalar o generalizar.
2. Del **texto libre** se quita todo lo que la sesión conoce y lo que detectan las reglas
   y un modelo de lenguaje alojado en tus servidores, sin acceso a Internet.
3. La **respuesta** se decodifica con los permisos de quien pregunta.

| Módulo | Qué hace |
|---|---|
| [`ai_privacy_guard`](ai_privacy_guard) | Políticas, motor, sesiones cifradas, auditoría y vista previa |
| [`ai_privacy_guard_ai`](ai_privacy_guard_ai) | Protección automática sobre el módulo nativo `ai` de Odoo Enterprise (agentes, chatter, `ai_fields`, acciones de servidor, *tools* y *embeddings*) |
| [`ai_privacy_guard_ner`](ai_privacy_guard_ner) | Detección con un modelo propio. Si falla, no se envía nada |
| [`ai_privacy_guard_assistant`](ai_privacy_guard_assistant) | «Preguntar a la IA» sobre un registro |

## Resultados

Con 85 textos que el módulo no había visto, y personas que no están en Odoo, oculta el
**98,4 %** de 375 datos y altera el 2,8 % de las palabras normales. El método y sus límites
están en [`benchmark`](benchmark). Ningún detector llega al 100 %: bloquea los campos donde
un error no sea aceptable.

## Pruébalo

```bash
docker compose -f docker-compose.dev.yml up
```

Abre <http://localhost:8069> (`admin` / `admin`) y ve a **AI Privacy → Live Preview**.

## Aviso legal

Los datos seudonimizados siguen siendo personales (RGPD, considerando 26). Es una medida
técnica (artículos 25 y 32): no es anonimización ni garantiza por sí sola el cumplimiento.
El proyecto está en fase alfa y no ha tenido una auditoría externa.

## Autor

[Jairo Gelpi](https://github.com/jairogelpi) · AGPL-3.0 o posterior
