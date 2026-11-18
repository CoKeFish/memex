"""Horas de un viaje: el mensaje dice la hora del LUGAR (con la zona de salida y la de llegada);
memex guarda la de Bogotá (para comparar, ordenar y avisar) y conserva la del lugar para mostrarla.
Caso real (2026-10-19): el bus Lisboa → Sevilla del 30 de octubre, 22:25 → 05:45 (UTC+01:00)."""

from __future__ import annotations

from datetime import date, time

from memex.modules.calendar.module import _to_local
from memex.modules.calendar.schema import CalendarEventItem


def _bus(**kw: object) -> CalendarEventItem:
    return CalendarEventItem(
        source_inbox_ids=(1,),
        title="Bus Lisboa - Sevilla",
        starts_on=date(2026, 10, 30),
        ends_on=date(2026, 10, 31),
        start_time=time(22, 25),
        end_time=time(5, 45),
        evidence="22:25 → 05:45",
        **kw,
    )


def test_salida_y_llegada_en_zonas_distintas() -> None:
    e = _to_local(_bus(tz="Europe/Lisbon", end_tz="Europe/Madrid"))
    # 22:25 Lisboa (UTC+0 tras el cambio de hora) = 17:25 Bogotá; 05:45 Sevilla (UTC+1) = 23:45.
    assert (e.starts_on, e.start_time) == (date(2026, 10, 30), time(17, 25))
    assert (e.ends_on, e.end_time) == (None, time(23, 45))
    assert e.hora_local == {
        "tz": "Europe/Lisbon",
        "inicio": "22:25",
        "dia_inicio": "2026-10-30",
        "end_tz": "Europe/Madrid",
        "fin": "05:45",
        "dia_fin": "2026-10-31",
    }
    assert e.tz is None and e.end_tz is None


def test_la_zona_de_la_llegada_no_se_aplica_a_la_salida() -> None:
    """El bug: «05:45 (UTC+01:00)» hacía correr también la salida (salía a las 16:25)."""
    e = _to_local(_bus(tz="Europe/Lisbon", end_tz="+01:00"))
    assert e.start_time == time(17, 25)


def test_hora_de_colombia_no_guarda_hora_local() -> None:
    e = _to_local(_bus(tz="-05:00"))
    assert e.start_time == time(22, 25) and e.hora_local is None


def test_sin_zona_queda_igual() -> None:
    e = _to_local(_bus())
    assert e.start_time == time(22, 25) and e.hora_local is None


def test_llegada_al_dia_siguiente_sin_fecha_de_fin() -> None:
    """Bogotá 07:45 → Madrid 00:20 (del 24): el modelo no siempre da la fecha de llegada."""
    e = _to_local(
        CalendarEventItem(
            source_inbox_ids=(1,),
            title="AS73",
            starts_on=date(2026, 10, 23),
            start_time=time(7, 45),
            end_time=time(0, 20),
            tz="America/Bogota",
            end_tz="Europe/Madrid",
            evidence="AS73",
        )
    )
    # 00:20 del 24 en Madrid (UTC+2) = 17:20 del 23 en Bogotá: después de la salida, no antes.
    assert (e.starts_on, e.start_time, e.ends_on, e.end_time) == (
        date(2026, 10, 23),
        time(7, 45),
        None,
        time(17, 20),
    )
    assert e.hora_local is not None and e.hora_local["dia_fin"] == "2026-10-24"
