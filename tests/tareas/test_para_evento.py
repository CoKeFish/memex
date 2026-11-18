"""Una tarea PARA un evento (preparativo): «llevar dos documentos con foto y audífonos de cable al
examen» salió del mismo correo que el examen y es suya; la app la muestra dentro del evento. Una
tarea sin evento (seguridad, responder un correo) sigue suelta."""

from __future__ import annotations

import asyncio
import json
from datetime import date, time
from typing import Any, cast
from uuid import uuid4

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.llm import LLMClient
from memex.modules.calendar.cli import main as cal_main
from memex.modules.calendar.domain import CalendarEvent
from memex.modules.contract import ModuleContext
from memex.modules.tareas import module as tareas
from memex.modules.tareas.cli import main as tareas_main
from memex.modules.tareas.extract import TareasModule
from memex.modules.tareas.module import evento_del_mensaje
from memex.modules.tareas.schema import TareaItem


def _ev(event_id: int, starts_on: date, ends_on: date | None = None) -> CalendarEvent:
    return CalendarEvent(
        event_id=event_id,
        title="x",
        starts_on=starts_on,
        ends_on=ends_on,
        start_time=None,
        end_time=None,
        location="",
    )


def test_regla_del_evento_del_mensaje() -> None:
    examen = _ev(1, date(2026, 10, 22))
    viaje = _ev(2, date(2026, 10, 24), date(2026, 10, 30))
    # Un solo evento: suyo si no tiene fecha o vence a más tardar ese día.
    assert evento_del_mensaje([examen], None) is examen
    assert evento_del_mensaje([examen], date(2026, 10, 22)) is examen
    assert evento_del_mensaje([examen], date(2026, 10, 20)) is examen
    assert evento_del_mensaje([examen], date(2026, 10, 25)) is None  # «mandar el informe después»
    # Varios: el único del día en que vence; sin fecha, ninguno (no adivinar).
    assert evento_del_mensaje([examen, viaje], date(2026, 10, 26)) is viaje
    assert evento_del_mensaje([examen, viaje], date(2026, 10, 22)) is examen
    assert evento_del_mensaje([examen, viaje], None) is None
    assert evento_del_mensaje([examen, _ev(3, date(2026, 10, 22))], date(2026, 10, 22)) is None
    assert evento_del_mensaje([], None) is None


def _ultimo_json(capsys: pytest.CaptureFixture[str]) -> Any:
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _evento(capsys: pytest.CaptureFixture[str], titulo: str, dia: str, hora: str) -> int:
    assert cal_main(["add", "--title", titulo, "--date", dia, "--time", hora, "--json"]) == 0
    return int(_ultimo_json(capsys)["consolidated_ids"][0])


def test_api_crea_lista_y_corrige_el_evento(
    capsys: pytest.CaptureFixture[str], client: Any
) -> None:
    sufijo = uuid4().hex[:5]
    examen = _evento(capsys, f"Examen de idiomas {sufijo}", "2026-12-03", "14:30")

    r = client.post(
        "/tareas",
        json={"title": f"Llevar dos documentos con foto {sufijo}", "evento_id": examen},
    )
    assert r.status_code == 201, r.text
    t = r.json()["tarea"]
    assert (
        t["calendar_event_id"] == examen and t["due_on"] == "2026-12-03"
    )  # sin fecha: la del evento
    assert t["evento"] == {
        "id": examen,
        "titulo": f"Examen de idiomas {sufijo}",
        "dia": "2026-12-03",
        "hora": "14:30",
    }
    assert "momento" not in t["metadata"]

    r = client.post(
        "/tareas",
        json={"title": f"Imprimir la citación {sufijo}", "evento_id": examen, "momento": "manana"},
    )
    assert r.status_code == 201, r.text
    otra = r.json()["tarea"]
    assert otra["metadata"]["momento"] == "manana"
    suelta = client.post("/tareas", json={"title": f"Responder el correo {sufijo}"}).json()["tarea"]
    assert suelta["evento"] is None

    r = client.get("/tareas?status=all&para_evento=true&due_after=2026-12-01")
    ids = {x["id"] for x in r.json()["items"]}
    assert {t["id"], otra["id"]} <= ids and suelta["id"] not in ids
    assert t["id"] not in {x["id"] for x in client.get("/tareas?para_evento=false").json()["items"]}

    # Ya no es para el evento; y el momento se puede quitar.
    r = client.patch(f"/tareas/{otra['id']}", json={"evento_id": None, "momento": None})
    assert r.status_code == 200, r.text
    assert r.json()["evento"] is None and "momento" not in r.json()["metadata"]
    assert client.post("/tareas", json={"title": "x", "evento_id": 999999999}).status_code == 422

    # CLI: una tarea suelta pasa a ser para el evento.
    assert tareas_main(["update", "--id", str(suelta["id"]), "--para-evento", str(examen)]) == 0
    assert tareas_main(["list", "--para-evento", "--json"]) == 0
    listado = _ultimo_json(capsys)
    fila = next(x for x in listado["items"] if x["id"] == suelta["id"])
    assert fila["evento"]["id"] == examen


def _source() -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO sources (user_id, name, type, config) "
                    "VALUES (1, :n, 'imap', '{}'::jsonb) RETURNING id"
                ),
                {"n": f"imap-{uuid4().hex[:6]}"},
            ).scalar_one()
        )


def _inbox(source_id: int) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    'VALUES (1, :s, :e, NOW(), \'{"subject": "citación"}\'::jsonb) RETURNING id'
                ),
                {"s": source_id, "e": uuid4().hex},
            ).scalar_one()
        )


class _CalendarioDeMentira:
    """El handle de calendar que ve el extractor: los eventos del mensaje, fijos."""

    def __init__(self, eventos: list[CalendarEvent]) -> None:
        self.eventos = eventos
        self.pedidos: list[tuple[int, ...]] = []

    def events_of_messages(self, inbox_ids: Any) -> list[CalendarEvent]:
        self.pedidos.append(tuple(inbox_ids))
        return self.eventos


def _persist(inbox_id: int, items: list[TareaItem], calendario: Any) -> int:
    async def run() -> int:
        with connection() as conn:
            ctx = ModuleContext(
                user_id=1,
                conn=conn,
                llm=cast(LLMClient, None),
                deps={"calendar": calendario} if calendario is not None else {},
                summary_id=None,
                inbox_ids=(inbox_id,),
            )
            return await TareasModule().persist(ctx, items)

    return asyncio.run(run())


def _fila(tarea_id: int) -> dict[str, Any]:
    with connection() as c:
        return tareas.get(c, 1, tarea_id)


def test_la_extraccion_ata_la_tarea_al_evento_del_mismo_mensaje(
    capsys: pytest.CaptureFixture[str],
) -> None:
    sufijo = uuid4().hex[:5]
    examen = _evento(capsys, f"Examen TEPI {sufijo}", "2026-12-10", "14:30")
    inbox = _inbox(_source())
    calendario = _CalendarioDeMentira(
        [
            CalendarEvent(
                event_id=examen,
                title="Examen",
                starts_on=date(2026, 12, 10),
                ends_on=None,
                start_time=time(14, 30),
                end_time=None,
                location="",
            )
        ]
    )
    # Una tarea sin fecha del mismo correo: es para el examen y vence ese día. Otra que vence
    # después no lo es.
    items = [
        TareaItem(
            title=f"Llevar audífonos de cable {sufijo}",
            evidence="traer audífonos de cable",
            source_inbox_ids=(inbox,),
        ),
        TareaItem(
            title=f"Mandar el informe del examen {sufijo}",
            due_on=date(2026, 12, 15),
            evidence="enviar el informe la semana siguiente",
            source_inbox_ids=(inbox,),
        ),
    ]
    assert _persist(inbox, items, calendario) == 2
    assert calendario.pedidos == [(inbox,)]  # una consulta por mensaje, no por tarea
    with connection() as c:
        filas = {
            r["title"]: r
            for r in c.execute(
                text(
                    "SELECT title, due_on, calendar_event_id FROM mod_tareas "
                    "WHERE user_id = 1 AND :i = ANY(source_inbox_ids)"
                ),
                {"i": inbox},
            ).mappings()
        }
    atada = filas[f"Llevar audífonos de cable {sufijo}"]
    assert atada["calendar_event_id"] == examen and atada["due_on"] == date(2026, 12, 10)
    assert filas[f"Mandar el informe del examen {sufijo}"]["calendar_event_id"] is None

    # El mismo correo se vuelve a leer (la tarea ya existe): queda atada igual, sin duplicarse.
    with connection() as c:
        c.execute(
            text("UPDATE mod_tareas SET calendar_event_id = NULL WHERE :i = ANY(source_inbox_ids)"),
            {"i": inbox},
        )
    assert _persist(inbox, items[:1], calendario) == 1
    with connection() as c:
        n, ev = c.execute(
            text(
                "SELECT count(*), max(calendar_event_id) FROM mod_tareas "
                "WHERE user_id = 1 AND :i = ANY(source_inbox_ids) AND title = :t"
            ),
            {"i": inbox, "t": f"Llevar audífonos de cable {sufijo}"},
        ).one()
    assert (n, ev) == (1, examen)

    # Sin calendar (apagado) las tareas nacen igual, sueltas.
    otro = _inbox(_source())
    assert (
        _persist(
            otro,
            [
                TareaItem(
                    title=f"Firmar el acta {sufijo}", evidence="firmar", source_inbox_ids=(otro,)
                )
            ],
            None,
        )
        == 1
    )


def test_el_evento_sigue_al_sobreviviente_de_una_fusion(capsys: pytest.CaptureFixture[str]) -> None:
    from memex.modules.calendar.manual import fusionar_eventos

    sufijo = uuid4().hex[:5]
    a = _evento(capsys, f"Hackatón día 3 {sufijo}", "2026-12-20", "08:40")
    b = _evento(capsys, f"Hackatón presentaciones {sufijo}", "2026-12-20", "08:00")
    with connection() as c:
        t = tareas.add(c, 1, title=f"Preparar el pitch {sufijo}", evento_id=b)
    fusionar_eventos(1, a, b)
    fila = _fila(int(t["id"]))
    assert fila["calendar_event_id"] == b and fila["evento"]["id"] == a
