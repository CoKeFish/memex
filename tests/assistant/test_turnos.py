"""Cada turno del asistente queda guardado, y lo que se ejecuta desde él lleva su origen hasta lo
que crea (un evento creado por el asistente dice quién lo pidió y qué se dijo)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import text

from memex.assistant import turnos
from memex.assistant.brain import TurnResult
from memex.assistant.executor import ExecResult
from memex.assistant.gateway import CONFIRM, Gateway, Incoming
from memex.assistant.session import SessionStore
from memex.core.origen import ORIGEN_ENV, con_origen
from memex.db import connection
from memex.modules.calendar.manual import add_event

from .test_gateway import FakeBrain, FakeStt, _collector


class _Executor:
    def __init__(self) -> None:
        self.origenes: list[str | None] = []

    async def run(self, command: str, *, origen: str | None = None) -> ExecResult:
        self.origenes.append(origen)
        return ExecResult(command, 0, "evento [12] creado")


@pytest.mark.asyncio
async def test_el_turno_se_guarda_y_lo_confirmado_lleva_su_origen(conn: Any) -> None:
    ex: Any = _Executor()
    gw = Gateway(
        brain=FakeBrain(
            [
                TurnResult(
                    reply="Propongo",
                    proposed_commands=["memex calendario add --title X --date 2026-11-01"],
                )
            ]
        ),
        transcriber=FakeStt(),
        executor=ex,
        sessions=SessionStore(),
        allowed_ids=frozenset({1}),
        codex_wait_s=1.0,
        codex_wait_max_s=2.5,
    )
    outs, send = _collector()
    await gw.handle(
        Incoming(-5, 1, "text", text="agendame X", context="la agenda", channel="app"), send
    )
    token = outs[-1].buttons[0][1].split(":")[-1]
    await gw.handle(
        Incoming(-5, 1, "callback", callback_data=f"{CONFIRM}:{token}", channel="app"), send
    )
    with connection() as c:
        row = c.execute(
            text("SELECT id, canal, texto, contexto, propuestos, ejecutados FROM assistant_turns")
        ).one()
    tid, canal, texto, contexto, propuestos, ejecutados = row
    assert canal == "app" and texto.startswith("agendame X") and contexto == "la agenda"
    assert propuestos == ["memex calendario add --title X --date 2026-11-01"]
    assert [e["exit"] for e in ejecutados] == [0]
    assert ex.origenes == [f"asistente:{tid}"]
    with connection() as c:
        desc = turnos.describir(c, 1, [f"asistente:{tid}"])
    assert desc[f"asistente:{tid}"].startswith("Lo pediste al asistente en la app el ")
    assert "«agendame X" in desc[f"asistente:{tid}"]


def test_lo_creado_en_un_proceso_con_origen_lo_guarda(
    conn: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert con_origen({"a": 1}) == {"a": 1}
    monkeypatch.setenv(ORIGEN_ENV, "asistente:42")
    assert con_origen() == {"origen": "asistente:42"}
    r = add_event(1, title="Clase de prueba", starts_on=date(2026, 11, 3))
    with connection() as c:
        meta = c.execute(
            text("SELECT metadata FROM mod_calendar_events WHERE id = :i"), {"i": r["event_ids"][0]}
        ).scalar_one()
    assert meta["origen"] == "asistente:42"


def test_la_fecha_sin_zona_se_lee_en_utc() -> None:
    from datetime import datetime

    # 01:43 UTC del 15 = 20:43 del 14 en Bogotá
    assert turnos.sin_rastro(datetime(2026, 10, 15, 1, 43)).startswith("Agregado a mano el 14 oct")
