"""«Salidas de hoy» en el resumen diario: qué tramos cuentan como salida y cómo se redactan."""

from __future__ import annotations

from typing import Any

from memex.notifications.producers.resumen import _fmt_salida, salidas_de_hoy


def _leg(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "title": "Clase",
        "event_start": "2026-06-17T09:00:00-05:00",
        "origin_kind": "casa",
        "origin": None,
        "kind": "tramo",
        "status": "ok",
        "travel_s": 2700,
        "leave_at": "2026-06-17T08:05:00-05:00",
        "recommended_mode": "transit",
        "modes": {
            "uber": {"duration_s": 1200, "leave_at": "2026-06-17T08:30:00-05:00", "summary": ""},
            "transit": {
                "duration_s": 2700,
                "leave_at": "2026-06-17T08:05:00-05:00",
                "summary": "B12 (bus)",
            },
        },
    }
    base.update(over)
    return base


def test_salidas_filtra_lo_que_no_es_una_salida() -> None:
    legs = [
        _leg(),
        _leg(kind="mismo_lugar", leave_at=None),
        _leg(kind="grueso", leave_at=None),
        _leg(kind="sin_origen", leave_at=None),
        _leg(status="pasado"),
        _leg(kind="vuelo", leave_at="2026-06-17T12:30:00-05:00"),
        _leg(kind="a_pie", modes={"a_pie": {"duration_s": 240, "leave_at": "x", "summary": ""}}),
    ]
    assert [lg["kind"] for lg in salidas_de_hoy(legs)] == ["tramo", "vuelo", "a_pie"]


def test_fmt_salida_desde_casa_con_dos_modos() -> None:
    line = _fmt_salida(_leg())
    assert line.startswith("• Salir 08:05 en transporte público hacia «Clase» (09:00) desde casa: ")
    assert "carro 20 min, salir 08:30" in line
    assert "transporte público 45 min (B12 (bus))" in line
    assert "NO LLEGÁS" not in line


def test_fmt_salida_desde_el_anterior_y_choque() -> None:
    line = _fmt_salida(
        _leg(
            origin_kind="anterior",
            origin={"title": "Reunión", "name": "Oficina"},
            status="no_llega",
            recommended_mode="uber",
        )
    )
    assert "desde «Reunión»" in line and line.endswith("— NO LLEGÁS desde el anterior")
    assert _fmt_salida(_leg(status="justo")).endswith("— justo")


def test_fmt_salida_vuelo() -> None:
    line = _fmt_salida(
        _leg(
            kind="vuelo",
            title="Vuelo a Lima",
            leave_at="2026-06-17T12:30:00-05:00",
            event_start="2026-06-17T15:00:00-05:00",
        )
    )
    assert line == "• 12:30 estar en el aeropuerto para «Vuelo a Lima» (15:00)"
