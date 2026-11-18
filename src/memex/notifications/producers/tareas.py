"""Productor `tareas_del_dia`: a la hora configurada, un aviso por tarea pendiente que vence HOY.

Las vencidas de días anteriores no se repiten acá (las lista el resumen diario cada mañana): un
recordatorio por tarea y por fecha límite, `tarea:<id>:<fecha>`. Severidad alta si la tarea es de
prioridad alta. Siempre plantilla.

Lo que el resumen de hoy ya listó no se repite (2026-09-30): cuando el equipo despierta después de
la hora de los dos, salían en el mismo minuto el resumen con «Tareas para hoy» y un mensaje suelto
por cada una de esas tareas. El aviso suelto queda para lo que el resumen no dijo (una tarea que
nació o cambió de fecha después del resumen).
"""

from __future__ import annotations

from datetime import datetime, time

from memex.modules.tareas.module import list_tareas
from memex.notifications import store
from memex.notifications.producers import Draft, ProducerContext, ProducerSpec
from memex.notifications.settings import parse_hhmm

NAME = "tareas_del_dia"
KIND = "tareas.vence_hoy"


def _listadas_en_el_resumen(ctx: ProducerContext) -> set[int]:
    """Ids de las tareas que el resumen de hoy ya trajo en «Tareas para hoy»."""
    facts = store.payload_of(
        ctx.conn, user_id=ctx.user_id, dedup_key=f"resumen:{ctx.now.date().isoformat()}"
    )
    if not facts:
        return set()
    out: set[int] = set()
    for t in facts.get("tareas_hoy") or []:
        if isinstance(t, dict) and t.get("id") is not None:
            out.add(int(t["id"]))
    return out


async def produce(ctx: ProducerContext) -> list[Draft]:
    hora = parse_hhmm(str(ctx.config["hora"]))
    if ctx.now.time() < hora:
        return []
    today = ctx.now.date()
    end_of_day = datetime.combine(today, time(23, 59, 59), tzinfo=ctx.now.tzinfo)
    ya_dichas = _listadas_en_el_resumen(ctx)
    out: list[Draft] = []
    for t in list_tareas(ctx.conn, ctx.user_id, due_before=today, limit=200):
        if t["due_on"] != today.isoformat() or int(t["id"]) in ya_dichas:
            continue
        parts = []
        if t.get("description"):
            parts.append(str(t["description"]))
        if t.get("asunto_name"):
            parts.append(f"Asunto: {t['asunto_name']}")
        parts.append(f"Prioridad {t['priority']}")
        out.append(
            Draft(
                kind=KIND,
                severity="alta" if t["priority"] == "alta" else "info",
                dedup_key=f"tarea:{t['id']}:{t['due_on']}",
                title=f"Vence hoy: {t['title']}",
                body=" · ".join(parts),
                facts={
                    "tarea_id": t["id"],
                    "title": t["title"],
                    "due_on": t["due_on"],
                    "priority": t["priority"],
                    "asunto": t.get("asunto_name"),
                },
                deep_link="/tareas",
                expires_at=end_of_day,
            )
        )
    return out


SPEC = ProducerSpec(
    name=NAME,
    audience="personal",
    description="Un aviso por tarea pendiente que vence hoy, a la hora configurada.",
    default_enabled=True,
    default_render="plantilla",
    default_config={"hora": "08:00"},
    produce=produce,
    llm_allowed=False,
)
