"""Itinerario: el minuto a minuto DENTRO de un evento (una hackatón es un evento por día con su
programa, no un evento por actividad)."""

from __future__ import annotations

import json
from datetime import date, time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from memex.db import connection
from memex.modules.calendar.cli import main as cal_main
from memex.modules.calendar.itinerario import como_texto, elegir, normalizar, parse_paso
from memex.modules.calendar.module import _metadata
from memex.modules.calendar.schema import CalendarEventItem


def test_normalizar_ordena_limpia_y_no_repite() -> None:
    pasos = normalizar(
        [
            {"hora": "09:00", "titulo": "Presentación del reto"},
            {"hora": "08:30", "titulo": " Registro  y networking ", "detalle": "50 participantes"},
            {"hora": None, "titulo": "Refrigerio"},
            {"hora": "09:00", "titulo": "presentación del reto"},  # repetido
            {"hora": "10:00", "titulo": ""},  # vacío
            "basura",
        ]
    )
    assert [(p["hora"], p["titulo"]) for p in pasos] == [
        ("08:30", "Registro y networking"),
        ("09:00", "Presentación del reto"),
        (None, "Refrigerio"),
    ]
    assert normalizar(None) == []


def test_parse_paso_y_texto() -> None:
    assert parse_paso("9:00-10:40 Mentorías | por grupo") == {
        "hora": "09:00",
        "fin": "10:40",
        "titulo": "Mentorías",
        "detalle": "por grupo",
    }
    assert parse_paso("Cierre")["hora"] is None
    with pytest.raises(ValueError):
        parse_paso("   ")
    texto = como_texto([parse_paso("8:40 Taller de pitch"), parse_paso("9:00-9:50 Pitch | 3 min")])
    assert texto == "08:40 Taller de pitch\n09:00-09:50 Pitch — 3 min"


def test_elegir_el_del_ganador_o_el_mas_largo() -> None:
    corto = [{"hora": "08:30", "titulo": "Registro"}]
    largo = [{"hora": "08:30", "titulo": "Registro"}, {"hora": "09:00", "titulo": "Reto"}]
    miembros: list[dict[str, Any]] = [
        {"id": 1, "itinerario": corto},
        {"id": 2, "itinerario": largo},
        {"id": 3},
    ]
    assert len(elegir(miembros, 1)) == 1
    assert len(elegir(miembros, 3)) == 2  # el ganador no tiene: el más largo
    assert elegir([{"id": 9}], 9) == []


def test_la_extraccion_lo_guarda_en_metadata() -> None:
    item = CalendarEventItem.model_validate(
        {
            "source_inbox_ids": [1],
            "title": "Hackatón — Día 3",
            "starts_on": "2026-10-22",
            "start_time": "08:40",
            "evidence": "x",
            "itinerario": [
                {"hora": "09:00", "titulo": "Presentación de los 10 grupos"},
                {"hora": "08:40", "fin": None, "titulo": "Taller de pitch", "detalle": ""},
            ],
        }
    )
    meta = _metadata(item)
    assert [p["hora"] for p in meta["itinerario"]] == ["08:40", "09:00"]
    sin = item.model_copy(update={"itinerario": ()})
    assert "itinerario" not in _metadata(sin)


def _ultimo_json(capsys: pytest.CaptureFixture[str]) -> Any:
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_cli_y_api(capsys: pytest.CaptureFixture[str], client: TestClient) -> None:
    rc = cal_main(
        [
            "add",
            "--title",
            "Hackatón — Día 2 (virtual)",
            "--date",
            "2026-10-21",
            "--time",
            "08:30",
            "--paso",
            "9:00-10:40 Mentorías | por grupo",
            "--paso",
            "8:30 Design Thinking",
            "--json",
        ]
    )
    assert rc == 0
    creado = _ultimo_json(capsys)
    cid = creado["consolidated_ids"][0]
    assert [p["titulo"] for p in creado["itinerario"]] == ["Design Thinking", "Mentorías"]

    eventos = client.get("/calendar/events").json()["items"]
    ev = next(e for e in eventos if e["id"] == cid)
    assert ev["itinerario"][1] == {
        "hora": "09:00",
        "fin": "10:40",
        "titulo": "Mentorías",
        "detalle": "por grupo",
    }

    # Reemplazar y borrar, por el id consolidado.
    assert cal_main(["itinerario", str(cid), "--paso", "10:40 Ajustes finales"]) == 0
    assert "10:40 Ajustes finales" in capsys.readouterr().out
    assert cal_main(["itinerario", str(cid)]) == 0
    with connection() as c:
        meta = c.execute(
            text(
                "SELECT e.metadata FROM mod_calendar_events e "
                "JOIN mod_calendar_event_links l ON l.event_id = e.id WHERE l.consolidated_id = :c"
            ),
            {"c": cid},
        ).scalar_one()
    assert "itinerario" not in meta
    assert cal_main(["itinerario", "999999", "--paso", "9:00 X"]) == 1


def test_schema_sin_itinerario_sigue_valido() -> None:
    item = CalendarEventItem.model_validate(
        {"source_inbox_ids": [1], "title": "Cita", "starts_on": date(2026, 10, 1), "evidence": "x"}
    )
    assert item.itinerario == () and item.start_time is None
    assert time(8, 30).strftime("%H:%M") == "08:30"
