"""Jueces atómicos de tareas: (1) «¿esta candidata es la MISMA tarea que la persona ya
completó, o una asignación nueva?» y (2) «¿es la MISMA tarea pendiente ya registrada, leída en
otra fuente con otras palabras, detalles nuevos o la fecha movida?». Arbitraje → codex
(consumer `tareas_judge`, fallback deepseek), como el resto de los jueces (regla del dueño:
DeepSeek para el volumen, codex para juzgar). Los llama la persistencia de `extract.py` solo
cuando la regla barata sospecha (`find_completed_cover`, `find_similar_candidates`); el título
exacto no pasa por acá. Prompts por categorías, sin marcas ni casos del usuario."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from memex.llm import ChatMessage, LLMClient, LLMResult

PURPOSE = "tareas_judge"
_MAX_TOKENS = 300
MIN_CONFIDENCE = 0.6

JUDGE_SYSTEM_PROMPT = (
    "Sos un juez de TAREAS personales. Te doy (A) una tarea que la persona ya marcó como\n"
    "HECHA, con su fecha de completado y el mensaje que la pidió, y (B) una candidata extraída\n"
    "de otro mensaje del mismo curso, programa o trámite, con su fecha.\n\n"
    "Decidí si B es la MISMA tarea que A (la persona ya la cumplió: otra foto de la misma\n"
    "consigna, la misma instrucción repetida, la misma entrega con otras palabras) o una\n"
    "asignación NUEVA que hay que hacer otra vez (otro ejercicio, otro video, otra entrega,\n"
    "aunque se parezca).\n"
    "Pistas: si B se pidió el mismo día o antes de que A se completara y describe lo mismo,\n"
    "es la misma; si B pide un material u objeto distinto (otro video, otra página, otro\n"
    "tema), es nueva.\n\n"
    'Respondé SOLO con JSON: {"same": true | false, "confidence": 0.0-1.0, '
    '"reason": "<corta>"}.'
)


@dataclass(frozen=True)
class Verdict:
    same: bool
    confidence: float
    reason: str


def parse_verdict(content: str) -> Verdict:
    """Tolerante: JSON inválido o sin `same` → «nueva» con confianza 0 (no se cubre nada)."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return Verdict(False, 0.0, "respuesta no parseable")
    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        return Verdict(False, 0.0, "forma inesperada")
    raw_same = data.get("same", data.get("misma"))
    if isinstance(raw_same, str):
        same = raw_same.strip().lower() in ("true", "si", "sí", "yes", "misma", "same")
    else:
        same = bool(raw_same)
    try:
        confidence = float(data.get("confidence", 0.5))
    except (TypeError, ValueError):
        confidence = 0.5
    confidence = min(1.0, max(0.0, confidence))
    return Verdict(same, confidence, str(data.get("reason", "") or "")[:300])


def user_content(
    done: Mapping[str, Any], *, new_title: str, new_evidence: str, new_day: date | None
) -> str:
    done_meta = done.get("metadata") or {}
    return (
        "(A) Tarea ya HECHA:\n"
        f"  título: {done.get('title')}\n"
        f"  completada el: {done.get('done_at')}\n"
        f"  evidencia del pedido: {done.get('evidence') or ''}\n"
        f"  evidencia de que la hizo: {done_meta.get('done_evidence') or ''}\n\n"
        "(B) Candidata:\n"
        f"  título: {new_title}\n"
        f"  pedida el: {new_day.isoformat() if new_day else 'desconocido'}\n"
        f"  evidencia: {new_evidence}\n"
    )


async def judge_same_task(
    llm: LLMClient,
    *,
    done: Mapping[str, Any],
    new_title: str,
    new_evidence: str,
    new_day: date | None,
) -> tuple[Verdict, LLMResult]:
    msgs = [
        ChatMessage("system", JUDGE_SYSTEM_PROMPT),
        ChatMessage(
            "user",
            user_content(done, new_title=new_title, new_evidence=new_evidence, new_day=new_day),
        ),
    ]
    result = await llm.complete(
        msgs, response_format="json_object", temperature=0.0, max_tokens=_MAX_TOKENS
    )
    return parse_verdict(result.content), result


# --- misma tarea PENDIENTE leída en otra fuente ----------------------------------------------- #

PENDING_JUDGE_SYSTEM_PROMPT = (
    "Sos un juez de TAREAS personales. Te doy (A) una tarea PENDIENTE ya registrada, con el\n"
    "mensaje que la pidió, su fecha límite y su detalle, y (B) una candidata extraída de OTRO\n"
    "mensaje del mismo curso, programa o trámite (otra fuente: un chat de grupo, una nota de\n"
    "clase, una diapositiva, un correo), con su fecha y su detalle.\n\n"
    "La misma obligación suele llegar por varias vías y con otras palabras, a veces con detalles\n"
    "nuevos (cuántas, qué página, en qué formato) o con el plazo movido. Decidí si B es la MISMA\n"
    "tarea que A (la misma obligación, aunque cambie la redacción, se sumen detalles o se mueva\n"
    "la fecha) o una tarea DISTINTA (otro ejercicio, otra página, otro video, otra entrega, otro\n"
    "paso del mismo proyecto, aunque se parezca).\n"
    "Pistas: mismo objeto y misma acción = misma; material u objeto distinto = distinta; el\n"
    "número de entrega o de paso distinto = distinta.\n"
    "TIEMPO: si B se pidió DESPUÉS de que venció el plazo de A, en otra sesión u otra semana, y\n"
    "no trae una fecha nueva ni dice que es lo mismo (prórroga, recordatorio, «sigue activa»),\n"
    "es una tarea NUEVA aunque use las mismas palabras: una consigna genérica («revisar el sitio\n"
    "y tomar notas», «mirar el video», «hacer los ejercicios») se repite cada sesión con otro\n"
    "material. Lo mismo si A y B son consignas genéricas pedidas en DÍAS distintos y con plazos\n"
    "distintos: una por sesión, salvo que citen el mismo material o la misma entrega.\n\n"
    'Respondé SOLO con JSON: {"same": true | false, "confidence": 0.0-1.0, '
    '"reason": "<corta>"}.'
)


def pending_user_content(
    existing: Mapping[str, Any],
    *,
    fixed_day: date | None,
    new_title: str,
    new_description: str,
    new_evidence: str,
    new_day: date | None,
    new_due: date | None,
    existing_about: str = "",
    new_about: str = "",
) -> str:
    # De QUÉ es cada una (el asunto o la pista del mensaje): sin eso el juez fundió «llevar el
    # billete para el tren a Córdoba» con «llevar el billete y la documentación para el bus a
    # Sevilla» (2026-11-03): la misma obligación, viajes distintos.
    return (
        "(A) Tarea PENDIENTE registrada:\n"
        f"  título: {existing.get('title')}\n"
        + (f"  de qué (asunto): {existing_about}\n" if existing_about else "")
        + f"  fecha límite: {existing.get('due_on') or 'sin fecha'}\n"
        f"  pedida el: {fixed_day.isoformat() if fixed_day else 'desconocido'}\n"
        f"  detalle: {existing.get('description') or ''}\n"
        f"  evidencia del pedido: {existing.get('evidence') or ''}\n\n"
        "(B) Candidata de otro mensaje:\n"
        f"  título: {new_title}\n"
        + (f"  de qué (asunto): {new_about}\n" if new_about else "")
        + f"  fecha límite: {new_due.isoformat() if new_due else 'sin fecha'}\n"
        f"  pedida el: {new_day.isoformat() if new_day else 'desconocido'}\n"
        f"  detalle: {new_description}\n"
        f"  evidencia: {new_evidence}\n"
    )


async def judge_same_pending(
    llm: LLMClient,
    *,
    existing: Mapping[str, Any],
    fixed_day: date | None,
    new_title: str,
    new_description: str,
    new_evidence: str,
    new_day: date | None,
    new_due: date | None,
    existing_about: str = "",
    new_about: str = "",
) -> tuple[Verdict, LLMResult]:
    msgs = [
        ChatMessage("system", PENDING_JUDGE_SYSTEM_PROMPT),
        ChatMessage(
            "user",
            pending_user_content(
                existing,
                fixed_day=fixed_day,
                new_title=new_title,
                new_description=new_description,
                new_evidence=new_evidence,
                new_day=new_day,
                new_due=new_due,
                existing_about=existing_about,
                new_about=new_about,
            ),
        ),
    ]
    result = await llm.complete(
        msgs, response_format="json_object", temperature=0.0, max_tokens=_MAX_TOKENS
    )
    return parse_verdict(result.content), result


# --- la pendiente era para lo que un aviso posterior CANCELÓ ---------------------------------- #

CANCEL_JUDGE_SYSTEM_PROMPT = (
    "Sos un juez de TAREAS personales. Te doy (A) una tarea PENDIENTE ya registrada, con el\n"
    "mensaje que la pidió, su fecha límite y su detalle, y (B) un AVISO posterior que dice que\n"
    "algo quedó SIN EFECTO: un viaje, una cita, una reserva, un evento o un pedido que se\n"
    "canceló, se suprimió, se anuló o ya no hace falta, con la fecha de eso si la dice.\n\n"
    "Decidí si A era para ESO que B cancela: la tarea pedía hacer justo lo cancelado, o era un\n"
    "preparativo suyo (llevar el billete del tren que se suprimió, completar el pago de la\n"
    "reserva anulada, llevar los papeles a la cita cancelada). Si es así, A ya no aplica. Si A\n"
    "es otra cosa que sigue en pie —otro viaje, otra cita, otro trámite del mismo asunto, otra\n"
    "fecha u otro destino—, no.\n"
    "Pistas: mismo objeto y misma fecha, o el preparativo del mismo compromiso = sí. Un\n"
    "preparativo vence el mismo día o la víspera (a veces unos días antes): una fecha cercana\n"
    "anterior no lo descarta. Lo descartan otro destino, otro objeto, otro medio (bus en vez\n"
    "de tren, otra aerolínea) u otra fecha que no sea la del compromiso ni la víspera. Si la\n"
    "tarea dice de qué viaje, cita o trámite es (su asunto o la pista del mensaje que la\n"
    "pidió), eso pesa más que el título. Un cambio de hora o de fecha no cancela nada.\n\n"
    'Respondé SOLO con JSON: {"same": true | false, "confidence": 0.0-1.0, '
    '"reason": "<corta>"}.'
)


def cancel_user_content(
    existing: Mapping[str, Any],
    *,
    fixed_day: date | None,
    cancel_title: str,
    cancel_evidence: str,
    cancel_day: date | None,
    cancel_date: date | None,
) -> str:
    # De qué viaje, cita o trámite es la tarea: el asunto donde vive y la pista que trajo el
    # mensaje que la pidió. Caso real (2026-11-07): «Llevar el billete para abordar el tren»
    # vivía en el asunto del bus (fusión equivocada) con la fecha corrida al 30/10, y el juez la
    # descartó por «fechas distintas»; su pista decía «Viaje Trenia Sevilla-Córdoba del 31 de
    # octubre».
    meta = existing.get("metadata") or {}
    asunto = str(existing.get("asunto_name") or "")
    pista = str(meta.get("asunto_hint") or "")
    return (
        "(A) Tarea PENDIENTE registrada:\n"
        f"  título: {existing.get('title')}\n"
        + (f"  asunto en el que vive: {asunto}\n" if asunto else "")
        + (f"  de qué es, según el mensaje que la pidió: {pista}\n" if pista else "")
        + f"  fecha límite: {existing.get('due_on') or 'sin fecha'}\n"
        f"  pedida el: {fixed_day.isoformat() if fixed_day else 'desconocido'}\n"
        f"  detalle: {existing.get('description') or ''}\n"
        f"  evidencia del pedido: {existing.get('evidence') or ''}\n\n"
        "(B) Aviso de cancelación:\n"
        f"  qué quedó sin efecto: {cancel_title}\n"
        f"  fecha de eso: {cancel_date.isoformat() if cancel_date else 'no la dice'}\n"
        f"  avisado el: {cancel_day.isoformat() if cancel_day else 'desconocido'}\n"
        f"  evidencia: {cancel_evidence}\n"
    )


async def judge_cancels_task(
    llm: LLMClient,
    *,
    existing: Mapping[str, Any],
    fixed_day: date | None,
    cancel_title: str,
    cancel_evidence: str,
    cancel_day: date | None,
    cancel_date: date | None,
) -> tuple[Verdict, LLMResult]:
    """`same=True` = la pendiente A era para lo que el aviso B canceló (ya no aplica)."""
    msgs = [
        ChatMessage("system", CANCEL_JUDGE_SYSTEM_PROMPT),
        ChatMessage(
            "user",
            cancel_user_content(
                existing,
                fixed_day=fixed_day,
                cancel_title=cancel_title,
                cancel_evidence=cancel_evidence,
                cancel_day=cancel_day,
                cancel_date=cancel_date,
            ),
        ),
    ]
    result = await llm.complete(
        msgs, response_format="json_object", temperature=0.0, max_tokens=_MAX_TOKENS
    )
    return parse_verdict(result.content), result
