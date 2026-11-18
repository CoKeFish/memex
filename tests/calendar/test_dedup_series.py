"""Dedup FASE 1 entre dos SERIES: se comparan por el patrón con que repiten, no por la regla
escrita igual. Caso real (2026-10-01): dos avisos del mismo curso —uno decía hasta cuándo iba y
el otro no— nunca fueron par, y la clase quedó dos veces en el calendario."""

from __future__ import annotations

from datetime import date, time
from typing import Any

from sqlalchemy import text

from memex.modules.calendar.dedup import DedupRow, _pattern_key, mark_duplicates, project_pair
from memex.modules.calendar.module import recheck_candidates
from memex.semantic.embedder import use_embedder

_WEEKDAYS = "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"


def _serie(
    event_id: int,
    title: str,
    recurrence: str,
    *,
    starts_on: date = date(2026, 9, 29),
    ends_on: date | None = None,
    location: str = "Salón 101, Sede Centro",
) -> DedupRow:
    return DedupRow(
        event_id=event_id,
        title=title,
        location=location,
        starts_on=starts_on,
        ends_on=ends_on,
        start_time=time(15, 10),
        end_time=None,
        recurrence=(recurrence,),
    )


def test_pattern_key_ignores_the_end_and_the_order_of_the_parts() -> None:
    base = _pattern_key((_WEEKDAYS,))
    assert _pattern_key((_WEEKDAYS + ";UNTIL=20261023",)) == base
    # Lo que devuelve un proveedor al hacer eco: otro orden y el fin con hora.
    eco = "RRULE:FREQ=WEEKLY;UNTIL=20261024T045959Z;BYDAY=MO,TU,WE,TH,FR"
    assert _pattern_key((eco,)) == base
    assert _pattern_key((_WEEKDAYS, "EXDATE:20261012")) == base  # las excepciones no cuentan
    assert _pattern_key(("RRULE:FREQ=WEEKLY;BYDAY=TU,TH",)) != base
    assert _pattern_key(("RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TU,WE,TH,FR",)) != base


def test_two_notices_of_the_same_course_are_a_pair_even_if_only_one_says_when_it_ends() -> None:
    con_fin = _serie(
        1,
        "Programa Intensivo - Nivel C1-2",
        _WEEKDAYS + ";UNTIL=20261023",
        ends_on=date(2026, 10, 23),
        location="salón 101 de la Sede Centro",
    )
    sin_fin = _serie(2, "Clase de inglés C1-2", _WEEKDAYS)
    with use_embedder(None):
        pairs = mark_duplicates([sin_fin], [con_fin])
    assert [(p.a_id, p.b_id) for p in pairs] == [(1, 2)]


def test_a_notice_sent_mid_course_is_compared_on_the_day_it_starts() -> None:
    curso = _serie(1, "Clase de inglés C1-2", _WEEKDAYS + ";UNTIL=20261023")
    recordatorio = _serie(2, "Clase de inglés C1-2", _WEEKDAYS, starts_on=date(2026, 10, 5))
    projected = project_pair(curso, recordatorio)
    assert projected is not None
    assert {r.starts_on for r in projected} == {date(2026, 10, 5)}
    assert all(r.ends_on is None and r.recurrence == () for r in projected)


def test_series_that_do_not_coincide_are_not_a_pair() -> None:
    curso = _serie(1, "Clase de inglés C1-2", _WEEKDAYS + ";UNTIL=20261023")
    # Otro patrón (martes y jueves), aunque se llame igual y sea a la misma hora.
    otro = _serie(2, "Clase de inglés C1-2", "RRULE:FREQ=WEEKLY;BYDAY=TU,TH")
    assert project_pair(curso, otro) is None
    # Mismo patrón pero empieza cuando la primera ya terminó: es el ciclo siguiente.
    siguiente = _serie(3, "Clase de inglés C1-2", _WEEKDAYS, starts_on=date(2026, 10, 26))
    assert project_pair(curso, siguiente) is None
    # Mismo patrón pero la segunda empieza un sábado: la primera no tiene clase ese día.
    sabado = _serie(4, "Clase de inglés C1-2", _WEEKDAYS, starts_on=date(2026, 10, 3))
    assert project_pair(curso, sabado) is None


def _event(conn: Any, title: str, *, recurrence: str | None = None, day: str = "2026-09-29") -> int:
    """Una serie (la clase de las 15:10 en el salón) o un evento suelto (una cita a las 09:00)."""
    return int(
        conn.execute(
            text(
                "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, location, "
                "starts_on, start_time, recurrence, commitment) VALUES (1, '{}', :t, :l, "
                ":d, :h, CAST(:r AS TEXT[]), 'confirmado') RETURNING id"
            ),
            {
                "t": title,
                "d": day,
                "l": "Salón 101" if recurrence else "Consultorio",
                "h": "15:10" if recurrence else "09:00",
                "r": [recurrence] if recurrence else [],
            },
        ).scalar_one()
    )


def _candidates(conn: Any) -> list[tuple[int, int]]:
    rows = conn.execute(
        text("SELECT event_a_id, event_b_id FROM mod_calendar_dedup_candidates ORDER BY 1, 2")
    ).all()
    return [(int(a), int(b)) for a, b in rows]


def test_recheck_series_only_registers_the_series_pair_and_skips_what_is_already_merged(
    conn: Any,
) -> None:
    con_fin = _event(conn, "Programa Intensivo C1-2", recurrence=_WEEKDAYS + ";UNTIL=20261023")
    sin_fin = _event(conn, "Clase de inglés C1-2", recurrence=_WEEKDAYS)
    cita = _event(conn, "Cita de control", day="2026-10-02")
    eco = _event(conn, "Cita de control", day="2026-10-02")
    suelta = _event(conn, "Cita de control", day="2026-10-02")
    with use_embedder(None):
        stats = recheck_candidates(conn, 1, series_only=True)
    assert stats["new_candidates"] == 1 and _candidates(conn) == [(con_fin, sin_fin)]

    # Sin acotar: las copias que ya están en el mismo consolidado (un evento y su eco) no se
    # vuelven a mandar al juez; la que sigue suelta sí forma par con cada una.
    cons = int(
        conn.execute(
            text(
                "INSERT INTO mod_calendar_consolidated (user_id, title, starts_on) "
                "VALUES (1, 'Cita de control', '2026-10-02') RETURNING id"
            )
        ).scalar_one()
    )
    for event_id in (cita, eco):
        conn.execute(
            text(
                "INSERT INTO mod_calendar_event_links (user_id, consolidated_id, event_id) "
                "VALUES (1, :c, :e)"
            ),
            {"c": cons, "e": event_id},
        )
    with use_embedder(None):
        recheck_candidates(conn, 1)
    assert _candidates(conn) == [(con_fin, sin_fin), (cita, suelta), (eco, suelta)]
