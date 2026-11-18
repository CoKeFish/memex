"""Cobertura de destinos (`geo/coverage.py`): estado de cada compromiso próximo y textos que
faltan. Solo DB."""

from __future__ import annotations

from datetime import date, time

from sqlalchemy import text

from memex.db import connection
from memex.geo.coverage import (
    GRUESO,
    RESUELTO,
    SIN_LUGAR,
    SIN_RESOLVER,
    VIRTUAL,
    coverage,
)

_START = date(2026, 10, 14)


def _place(name: str, *, coarse: bool = False) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO geo_places (user_id, name, formatted_address, lat, lng, coarse) "
                    "VALUES (1, :n, '', 4.6, -74.0, :c) RETURNING id"
                ),
                {"n": name, "c": coarse},
            ).scalar_one()
        )


def _event(
    title: str,
    location: str,
    *,
    day: int = 14,
    start_time: time | None = time(10, 0),
    place_id: int | None = None,
    deleted: bool = False,
) -> None:
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO mod_calendar_consolidated "
                "(user_id, title, starts_on, start_time, location, place_id, deleted, "
                " deleted_source) "
                "VALUES (1, :t, :d, :st, :loc, :p, :del, CASE WHEN :del THEN 'user' END)"
            ),
            {
                "t": title,
                "d": date(2026, 10, day),
                "st": start_time,
                "loc": location,
                "p": place_id,
                "del": deleted,
            },
        )


def test_coverage_statuses_and_pending_texts() -> None:
    campus = _place("Universidad")
    lima = _place("Lima", coarse=True)
    _event("Clase", "Edificio Norte, Salón 201", place_id=campus)
    _event("Viaje", "Lima", day=15, place_id=lima)
    _event("Reunión", "Modalidad virtual", day=15, start_time=time(15, 0))
    _event("Plazo", "", day=16, start_time=None)
    _event("Taller", "In Person", day=16, start_time=time(8, 0))  # relleno = sin lugar
    _event("Cita", "Consultorio 302", day=16)
    _event("Cita 2", "consultorio 302", day=17)  # mismo texto, otra grafía → un solo pendiente
    _event("Charla", "Auditorio Sur", day=18)
    _event("Fuera", "Auditorio Sur", day=30)  # fuera del horizonte (14 días)
    _event("Borrado", "Auditorio Sur", day=18, deleted=True)

    with connection() as c:
        report = coverage(c, 1, start=_START, days=14)

    assert [(r.title, r.status) for r in report.rows] == [
        ("Clase", RESUELTO),
        ("Viaje", GRUESO),
        ("Reunión", VIRTUAL),
        ("Taller", SIN_LUGAR),
        ("Cita", SIN_RESOLVER),
        ("Plazo", SIN_LUGAR),  # sin hora → después de los del día con hora
        ("Cita 2", SIN_RESOLVER),
        ("Charla", SIN_RESOLVER),
    ]
    assert report.rows[0].place_name == "Universidad"
    assert report.counts == {RESUELTO: 1, GRUESO: 1, VIRTUAL: 1, SIN_LUGAR: 2, SIN_RESOLVER: 3}
    assert report.pendientes == [("Consultorio 302", 2), ("Auditorio Sur", 1)]
    d = report.to_dict()
    assert d["pendientes"][0] == {"location": "Consultorio 302", "count": 2}
    assert d["rows"][5]["start_time"] is None


def test_coverage_empty() -> None:
    with connection() as c:
        report = coverage(c, 1, start=_START, days=7)
    assert report.rows == [] and report.pendientes == []
    assert sum(report.counts.values()) == 0


def test_recurring_series_without_place_counts_each_day_as_unresolved() -> None:
    from sqlalchemy import text as _text

    from memex.db import connection as _connection

    with _connection() as c:
        c.execute(
            _text(
                "INSERT INTO mod_calendar_consolidated "
                "(user_id, title, starts_on, start_time, location, commitment, recurrence, "
                " series_id) "
                "VALUES (1, 'Clase', DATE '2026-10-05', TIME '15:10', 'salón 101 de la sede x', "
                "        'confirmado', "
                "        ARRAY['RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;UNTIL=20261023'], "
                "        'memex:clase')"
            )
        )
        rep = coverage(c, 1, start=date(2026, 10, 12), days=6)
    assert rep.counts[SIN_RESOLVER] == 5
    assert rep.pendientes == [("salón 101 de la sede x", 5)]
