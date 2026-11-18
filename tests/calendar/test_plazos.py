"""Un plazo no es un evento (2026-10-14): el evento sin hora que es el vencimiento de una tarea del
mismo mensaje se retira; una cita con hora, un anuncio abierto o un evento sin tarea parecida
quedan."""

from __future__ import annotations

import json
from datetime import date, time, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import text

from memex.db import connection
from memex.modules.calendar.consolidate import run_consolidation
from memex.modules.calendar.plazos import retire_task_deadlines, same_matter


def test_same_matter_por_raices_de_palabras() -> None:
    assert same_matter(
        "Plazo para confirmar asistencia al Hackatón Puerto",
        "Confirmar si asistir con el auxilio de viaje aprobado",
    )
    assert same_matter(
        "Entrega de documentos de migración al plan DIND07",
        "Diligenciar y enviar los documentos de migración a DIND07",
    )
    assert not same_matter("Concierto en el parque", "Enviar la postulación")
    assert not same_matter(
        "Plazo de entrega", "Fecha límite para entregar"
    )  # solo vocabulario del plazo


_DIA = date.today() + timedelta(days=9)


def _mail(subject: str) -> int:
    with connection() as c:
        src = int(
            c.execute(
                text(
                    "INSERT INTO sources (user_id, name, type) VALUES (1, :n, 'imap') RETURNING id"
                ),
                {"n": f"imap-{uuid4().hex[:6]}"},
            ).scalar_one()
        )
        return int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    "VALUES (1, :s, :e, NOW(), CAST(:p AS JSONB)) RETURNING id"
                ),
                {
                    "s": src,
                    "e": uuid4().hex,
                    "p": json.dumps({"subject": subject, "body_text": "x"}),
                },
            ).scalar_one()
        )


def _event(
    inbox_id: int, title: str, *, start_time: time | None = None, commitment: str = "confirmado"
) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, starts_on, "
                    "start_time, commitment) VALUES (1, ARRAY[:i]::bigint[], :t, :d, :st, :cm) "
                    "RETURNING id"
                ),
                {"i": inbox_id, "t": title, "d": _DIA, "st": start_time, "cm": commitment},
            ).scalar_one()
        )


def _task(inbox_id: int, title: str) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO mod_tareas (user_id, title, due_on, origin, source_inbox_ids) "
                    "VALUES (1, :t, :d, 'extraction', ARRAY[:i]::bigint[]) RETURNING id"
                ),
                {"t": title, "d": _DIA, "i": inbox_id},
            ).scalar_one()
        )


def _status(event_id: int) -> dict[str, Any]:
    with connection() as c:
        row = c.execute(
            text("SELECT provider_status, metadata FROM mod_calendar_events WHERE id = :e"),
            {"e": event_id},
        ).first()
    assert row is not None
    return {"ps": row[0], "md": row[1]}


def test_el_plazo_de_una_tarea_se_retira_y_sale_del_consolidado() -> None:
    m = _mail("Your travel support is approved")
    plazo = _event(m, "Plazo para confirmar asistencia al hackatón")
    tarea = _task(m, "Confirmar si asistir con el auxilio de viaje aprobado")
    run_consolidation(1)

    with connection() as c:
        assert retire_task_deadlines(c, 1) == 1
        assert retire_task_deadlines(c, 1) == 0  # idempotente
    st = _status(plazo)
    assert st["ps"] == "cancelled"
    assert st["md"]["cancelled_kind"] == "plazo_de_tarea"
    assert st["md"]["cancelled_task_id"] == tarea

    run_consolidation(1)
    with connection() as c:
        row = c.execute(
            text(
                "SELECT c.deleted, c.deleted_source FROM mod_calendar_consolidated c "
                "JOIN mod_calendar_event_links l ON l.consolidated_id = c.id WHERE l.event_id = :e"
            ),
            {"e": plazo},
        ).first()
    assert row is not None and (row[0], row[1]) == (True, "orphaned")


def test_lo_que_no_es_plazo_queda() -> None:
    m = _mail("Convocatoria y cita")
    _task(m, "Enviar la postulación")
    con_hora = _event(m, "Entrevista de la postulación", start_time=time(10, 0))
    anuncio = _event(m, "Cierre de la postulación", commitment="anuncio")
    distinto = _event(m, "Concierto en el parque")
    otro_mensaje = _event(_mail("Otro correo"), "Enviar la postulación final")

    with connection() as c:
        assert retire_task_deadlines(c, 1) == 0
    for eid in (con_hora, anuncio, distinto, otro_mensaje):
        assert _status(eid)["ps"] is None
