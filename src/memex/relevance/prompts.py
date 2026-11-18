"""Prompts + parsers del gate de relevancia y de la minería de reglas.

El criterio del portero: el blacklist determinista ya filtró newsletters obvias; lo que llega
acá es batch/individual. `relevant` = contenido con valor para el archivo personal (hechos de
la vida del usuario: transacciones, eventos, trámites, comunicaciones dirigidas) O publicidad
que toca un INTERÉS declarado (los intereses son la lista de rescate: la motivación del módulo
es que el router descartaba promociones que el dueño SÍ quiere). `not_relevant` =
publicidad/ruido genérico que no toca ningún interés. Ante duda → `insufficient` (cola de
revisión manual): el gate nunca adivina.

Parsers tolerantes (precedente `parse_routing`): JSON inválido → None (la ventana queda en
error, reintentable); un id sin veredicto o con veredicto inválido cae a `insufficient`
(fallback conservador → lo decide el humano, no se pierde ni se procesa a ciegas).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from memex.core.localtime import local_iso
from memex.relevance.verdicts import TIPO_OTRO, TIPOS, VERDICTS

GATE_SYSTEM_PROMPT = (
    "Sos el PORTERO de relevancia de un archivo personal: decidís qué correos vale la pena "
    "procesar (resumir y extraer datos) y cuáles son ruido. Te paso los INTERESES PERSONALES "
    "del usuario y una lista de correos en JSON (cada uno con `id`, `ts` y `text`).\n"
    "Veredicto por correo:\n"
    "- `relevant`: tiene valor para el archivo personal — hechos REALES de la vida del usuario "
    "(transacciones/recibos con monto, COBROS/deudas/avisos de cobranza —aunque no traigan "
    "monto exacto—, PAGOS RECHAZADOS o fallidos de cualquier servicio o suscripción y avisos de "
    "suspensión por falta de pago —finanzas los registra como pendientes—, eventos a los que "
    "asiste, trámites, viajes, mensajes de PERSONAS dirigidos a él) — O una OPORTUNIDAD "
    "CONCRETA que encaje con un interés declarado, o una novedad/lanzamiento de una herramienta "
    "que el usuario USA. "
    "La publicidad NO es relevant por mencionar un tema de pasada: solo si es una oferta concreta "
    "sobre algo que usa o le sirve de verdad. Un CONCURSO/competencia que es gancho de marketing "
    "de una herramienta es promo, NO una oportunidad real: va a `not_relevant`. "
    "UMBRAL DE SIGNIFICANCIA: lo MENOR, trivial o muy pequeño NO es relevant aunque toque un "
    "interés o una herramienta que usa. Solo lo SUSTANTIVO o de impacto real entra; ante algo "
    "poco relevante o muy pequeño, preferí `not_relevant`.\n"
    "- `not_relevant`: publicidad/promoción genérica que no encaja con un interés concreto; los "
    "reportes/digests automáticos de estadísticas de una herramienta —el dato vive en la "
    "herramienta, el email es solo un digest—; los changelogs, newsletters y webinars generales "
    "de una herramienta que usa (solo un RELEASE MAYOR con nombre y número de versión es "
    "relevant); las notificaciones automáticas RUTINARIAS de una plataforma (actividad, avisos "
    "de uso, recordatorios de la propia plataforma), salvo las alertas de SEGURIDAD sobre algo "
    "suyo; las notificaciones RUTINARIAS de seguridad o cuenta (alertas de login, 2FA, "
    "'verificá tu email', 'almacenamiento lleno', cambio de contraseña), salvo que reporten una "
    "transacción real o exijan una acción concreta del usuario; el correo de "
    "BIENVENIDA/onboarding de una herramienta nueva; el marketing de cursos o certificados "
    "pagos; y un cambio de TÉRMINOS o política legal, salvo que cambie el PRECIO o los LÍMITES "
    "de uso que lo afectan. Lo que este usuario en particular quiere o no quiere lo dicen sus "
    "INTERESES: seguilos antes que estas reglas generales.\n"
    "- `insufficient`: no se puede decidir con este contenido (ambiguo, cortado, sin señal). "
    "Ante la duda usá `insufficient`, NUNCA adivines.\n"
    "Además del veredicto, decí de qué TIPO es cada correo (independiente de si es relevante): "
    "`oferta` = descuento, promoción, rebaja o precio de un producto o servicio; `evento` = "
    "anuncia un evento, charla, convocatoria o feria con fecha; `otro` = lo demás.\n"
    "Respondé SOLO con un objeto JSON con esta forma exacta:\n"
    '{"verdicts": [{"id": <id del correo>, "verdict": "relevant" | "not_relevant" | '
    '"insufficient", "tipo": "oferta" | "evento" | "otro", '
    '"reason": "<motivo corto, max 120 chars>"}, ...]}\n'
    "Incluí un veredicto para CADA correo de la lista, sin texto fuera del JSON."
)


def build_gate_user_content(interests: Sequence[str], messages_json: str) -> str:
    """Arma el turno `user` del gate: intereses (bullets) + mensajes (misma convención de
    marcador `Mensajes (JSON):` que el ruteo, para que los fakes de test ramifiquen igual)."""
    interests_str = (
        "\n".join(f"- {i}" for i in interests) if interests else "- (sin intereses declarados)"
    )
    return (
        f"Intereses personales del usuario:\n{interests_str}\n\nMensajes (JSON):\n{messages_json}"
    )


def _strip_fences(content: str) -> str:
    """Tolera respuestas envueltas en fences ```json ... ``` (los modelos a veces los agregan)."""
    cleaned = content.strip()
    if cleaned.startswith("```"):
        first_newline = cleaned.find("\n")
        if first_newline != -1:
            cleaned = cleaned[first_newline + 1 :]
        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3]
    return cleaned.strip()


#: reason de fallback cuando el LLM omitió o malformó el veredicto de un id esperado.
_FALLBACK_REASON = "veredicto faltante o inválido del LLM"


def parse_gate_verdicts(
    content: str, expected_ids: set[int]
) -> dict[int, tuple[str, str, str]] | None:
    """Parsea `{"verdicts": [...]}` → {inbox_id: (verdict, reason, tipo)} cubriendo TODOS los ids.

    JSON inválido o shape inesperado → None (ventana en error, reintentable). Un id esperado
    sin veredicto válido cae a `insufficient` (conservador). Ids no esperados se ignoran. `tipo`
    (oferta | evento | otro) es opcional: si falta o es inválido, `otro`.
    """
    try:
        data = json.loads(_strip_fences(content))
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("verdicts"), list):
        return None

    raw_by_id: dict[int, tuple[str, str, str]] = {}
    for item in data["verdicts"]:
        if not isinstance(item, dict):
            continue
        try:
            iid = int(item.get("id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        verdict = str(item.get("verdict", "")).strip()
        if verdict not in VERDICTS:
            continue
        tipo = str(item.get("tipo", "")).strip().lower()
        if tipo not in TIPOS:
            tipo = TIPO_OTRO
        raw_by_id[iid] = (verdict, str(item.get("reason", "")).strip(), tipo)

    return {
        iid: raw_by_id.get(iid, ("insufficient", _FALLBACK_REASON, TIPO_OTRO))
        for iid in expected_ids
    }


#: Espec común del formato de regla COMPUESTA (remitente + patrón REGEX) + salida.
_COMPOSITE_RULE_SPEC = (
    "Cada regla combina un REMITENTE y un PATRÓN (REGEX), los dos con AND:\n"
    "- `sender_kind`: 'sender_email' (remitente exacto) | 'sender_domain' (dominio exacto) | "
    "'list_id' (List-Id exacto); `sender_value`: el valor.\n"
    "- `pattern`: un REGEX que delimita ESA clase; `match_field`: 'subject' | 'body' | "
    "'subject_or_body' (contra qué se aplica).\n"
    "REGLAS DEL REGEX (se valida y se rechaza si no cumple):\n"
    "- En MINÚSCULA y ANCLADO/ESTRUCTURAL (`^`, `$`, estructura del dominio): el texto se compara "
    "en minúscula.\n"
    "- NUNCA un fragmento corto suelto dentro de palabra ('off' matchearía 'official'); usá "
    "límites explícitos como `(^|[^a-z])off([^a-z]|$)`.\n"
    "- Permitido: literales, `.` `^` `$` `*` `+` `?` `{n,m}`, clases `[...]`, `\\d` `\\s`, `|`, "
    "grupos `(...)` `(?:...)`. PROHIBIDO: `\\b` `\\w`, lookahead/lookbehind, backreferences, flags "
    "`(?i)` (para «palabra entera» usá clases explícitas, no `\\b`).\n"
    "- Preferí `match_field`='body' cuando el ASUNTO varía pero el cuerpo repite una estructura "
    "(ej. un footer de notificación).\n"
    "Si para un remitente NO ves un patrón claro y recurrente, NO propongas regla (datos "
    "insuficientes para esa clase).\n"
    "Ejemplos de `pattern`: `^re: \\[.+/.+\\]` (hilos de github, en subject); "
    "`you are receiving this because you are subscribed` (footer, en body).\n"
    "Respondé SOLO con un objeto JSON con esta forma exacta:\n"
    '{"rules": [{"sender_kind": "<kind>", "sender_value": "<valor>", "pattern": "<regex en '
    'minúscula>", "match_field": "subject|body|subject_or_body", "rationale": "<por qué, max 200 '
    'chars>"}, ...]}\n'
    'Si no hay patrones claros, devolvé {"rules": []}.'
)

BLOCK_RULES_SYSTEM_PROMPT = (
    "Sos el analista de patrones de un gate de relevancia de correos. Te paso un AGREGADO de los "
    "correos que el gate marcó como NO relevantes (publicidad/ruido), agrupados por dominio del "
    "remitente, con conteos, remitentes y asuntos de ejemplo. Proponé reglas DETERMINISTAS para "
    "que esa clase de correos NO vuelva a gastar LLM (quedan `not_relevant`).\n"
    + _COMPOSITE_RULE_SPEC
    + "\nCada regla se validará contra el histórico (dry run): si atrapa un correo RELEVANTE será "
    "rechazada, así que sé preciso, no agresivo."
)

ALLOW_RULES_SYSTEM_PROMPT = (
    "Sos el analista de patrones de un gate de relevancia de correos. Te paso un AGREGADO de los "
    "correos que el gate marcó como RELEVANTES (con valor para el archivo personal) o que el dueño "
    "rescató a mano, agrupados por dominio del remitente, con conteos, remitentes y asuntos de "
    "ejemplo. Proponé reglas DETERMINISTAS para que esa clase de correos ENTRE directo sin gastar "
    "LLM (quedan `relevant`).\n"
    + _COMPOSITE_RULE_SPEC
    + "\nCada regla se validará contra el histórico (dry run): si atrapa un correo NO relevante "
    "será rechazada, así que sé preciso, no agresivo."
)


def rules_system_prompt(effect: str) -> str:
    """El system prompt de minería según la polaridad (`allow`=relevantes; el resto, ruido)."""
    return ALLOW_RULES_SYSTEM_PROMPT if effect == "allow" else BLOCK_RULES_SYSTEM_PROMPT


def build_rules_user_content(aggregates_json: str) -> str:
    """Arma el turno `user` de la minería: el agregado por remitente en JSON."""
    return f"Correos agrupados por remitente (JSON):\n{aggregates_json}"


#: Piso de longitud del patrón mineado: descarta fragmentos de 2-3 chars (el footgun del substring).
_MIN_PATTERN_LEN = 4


def parse_rule_proposals(content: str) -> list[dict[str, str]] | None:
    """Parsea `{"rules": [...]}` → [{sender_kind, sender_value, pattern, match_field, rationale}].

    None si el JSON es inválido. Las reglas mineadas son COMPUESTAS: una propuesta sin remitente
    válido (kind+value) Y patrón+campo válidos se descarta (no rompe la corrida) — incluye el caso
    «datos insuficientes» (`{"rules": []}`). Exige un patrón de longitud razonable (sin
    fragmentos de 2-3 chars). La validación REAL (dialecto + dry run) la hace el caller; acá solo
    se sanea el shape.
    """
    from memex.relevance.rules import MATCH_FIELDS, SENDER_KINDS

    try:
        data = json.loads(_strip_fences(content))
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        return None
    proposals: list[dict[str, str]] = []
    for item in data["rules"]:
        if not isinstance(item, dict):
            continue
        sender_kind = str(item.get("sender_kind", "")).strip()
        sender_value = str(item.get("sender_value", "")).strip()
        pattern = str(item.get("pattern", "")).strip()
        match_field = str(item.get("match_field", "")).strip()
        if (
            sender_kind not in SENDER_KINDS
            or not sender_value
            or len(pattern) < _MIN_PATTERN_LEN
            or match_field not in MATCH_FIELDS
        ):
            continue
        proposals.append(
            {
                "sender_kind": sender_kind,
                "sender_value": sender_value,
                "pattern": pattern,
                "match_field": match_field,
                "rationale": str(item.get("rationale", "")).strip(),
            }
        )
    return proposals


def build_messages_json(rows: Sequence[Any], rendered: Sequence[str]) -> str:
    """JSON `[{id, ts, text}]` del lote (misma forma que el ruteo del orquestador)."""
    items = [
        {"id": row.inbox_id, "ts": local_iso(row.occurred_at), "text": text}
        for row, text in zip(rows, rendered, strict=True)
    ]
    return json.dumps(items, ensure_ascii=False)
