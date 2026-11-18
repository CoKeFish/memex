"""Recorridos por día (`geo/itinerary.py`) y su endpoint `GET /geo/map` (+ `GET /geo/coverage`).
Solo DB: lo que el calendario declara con lugar resuelto, por día y en orden de hora."""

from __future__ import annotations

from datetime import date, time
from typing import Any

from sqlalchemy import text

from memex.db import connection
from memex.geo.itinerary import itinerary


def _place(
    name: str,
    *,
    lat: float = 4.6,
    lng: float = -74.0,
    coarse: bool = False,
    source: str = "geocode",
    user_id: int = 1,
) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO geo_places (user_id, name, formatted_address, lat, lng, coarse, "
                    "source) VALUES (:u, :n, :a, :lat, :lng, :c, :s) RETURNING id"
                ),
                {
                    "u": user_id,
                    "n": name,
                    "a": f"{name} 123",
                    "lat": lat,
                    "lng": lng,
                    "c": coarse,
                    "s": source,
                },
            ).scalar_one()
        )


def _event(
    title: str,
    day: date,
    *,
    start_time: time | None,
    place_id: int | None,
    commitment: str = "confirmado",
    deleted: bool = False,
    user_id: int = 1,
) -> None:
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO mod_calendar_consolidated "
                "(user_id, title, starts_on, start_time, location, place_id, commitment, deleted, "
                " deleted_source) "
                "VALUES (:u, :t, :d, :st, 'x', :p, :cm, :del, CASE WHEN :del THEN 'user' END)"
            ),
            {
                "u": user_id,
                "t": title,
                "d": day,
                "st": start_time,
                "p": place_id,
                "cm": commitment,
                "del": deleted,
            },
        )


def _seed() -> dict[str, int]:
    casa = _place("Casa", lat=4.70, lng=-74.05, source="ancla")
    uni = _place("Universidad", lat=4.63, lng=-74.06)
    clinica = _place("Clínica", lat=4.65, lng=-74.07)
    lima = _place("Lima", lat=-12.05, lng=-77.04, coarse=True)
    _event("Clase", date(2026, 10, 15), start_time=time(8, 0), place_id=uni)
    _event("Cita", date(2026, 10, 15), start_time=time(15, 0), place_id=clinica)
    _event("Charla", date(2026, 10, 15), start_time=None, place_id=uni)  # sin hora → al final
    _event("Hackathon", date(2026, 10, 17), start_time=None, place_id=lima, commitment="anuncio")
    _event("Sin lugar", date(2026, 10, 16), start_time=time(9, 0), place_id=None)
    _event("Borrado", date(2026, 10, 16), start_time=time(9, 0), place_id=uni, deleted=True)
    _event("Fuera", date(2026, 11, 20), start_time=time(9, 0), place_id=uni)
    return {"casa": casa, "uni": uni, "clinica": clinica, "lima": lima}


def test_itinerary_groups_by_day_in_time_order_and_lists_anchors() -> None:
    ids = _seed()
    with connection() as c:
        it = itinerary(c, 1, start=date(2026, 10, 14), end=date(2026, 10, 31))

    assert [d.date.isoformat() for d in it.days] == ["2026-10-15", "2026-10-17"]
    day = it.days[0]
    assert [(s.title, s.place_name) for s in day.stops] == [
        ("Clase", "Universidad"),
        ("Cita", "Clínica"),
        ("Charla", "Universidad"),
    ]
    assert it.days[1].stops[0].coarse is True
    assert it.days[1].stops[0].commitment == "anuncio"
    # lugares: las anclas primero (aunque sin compromisos), luego los visitados; el ausente no está
    assert [(p.name, p.visits, p.source) for p in it.places] == [
        ("Casa", 0, "ancla"),
        ("Universidad", 2, "geocode"),
        ("Clínica", 1, "geocode"),
        ("Lima", 1, "geocode"),
    ]
    assert it.places[0].id == ids["casa"]
    assert it.counts == {"stops": 4, "days": 2, "places": 4, "coarse_stops": 1}


def test_itinerary_scoped_by_user(seed_user2: int) -> None:
    _seed()
    other = _place("Otra", user_id=seed_user2)
    _event("Ajeno", date(2026, 10, 15), start_time=time(8, 0), place_id=other, user_id=seed_user2)
    with connection() as c:
        mine = itinerary(c, 1, start=date(2026, 10, 1), end=date(2026, 10, 31))
        theirs = itinerary(c, seed_user2, start=date(2026, 10, 1), end=date(2026, 10, 31))
    assert all(s.title != "Ajeno" for d in mine.days for s in d.stops)
    assert [s.title for d in theirs.days for s in d.stops] == ["Ajeno"]
    assert [p.name for p in theirs.places] == ["Otra"]


def test_geo_map_endpoint_shape_and_range(client: Any) -> None:
    _seed()
    body = client.get("/geo/map?from=2026-10-14&to=2026-10-31").json()
    assert body["start"] == "2026-10-14" and body["end"] == "2026-10-31"
    assert [d["date"] for d in body["days"]] == ["2026-10-15", "2026-10-17"]
    stop = body["days"][0]["stops"][0]
    assert stop["title"] == "Clase" and stop["start_time"] == "08:00:00"
    assert stop["place_name"] == "Universidad" and stop["coarse"] is False
    assert {"lat", "lng", "place_address", "commitment", "event_id"} <= set(stop)
    assert body["places"][0]["source"] == "ancla"
    assert body["counts"]["stops"] == 4

    assert client.get("/geo/map?from=2026-10-31&to=2026-10-14").status_code == 422
    assert client.get("/geo/map?from=2024-01-01&to=2026-10-14").status_code == 422
    assert client.get("/geo/map").status_code == 200  # default: ±30 días desde hoy


def test_geo_coverage_endpoint(client: Any) -> None:
    _seed()
    body = client.get("/geo/coverage?from=2026-10-14&days=7").json()
    assert body["start"] == "2026-10-14" and body["days"] == 7
    assert body["counts"]["resuelto"] == 3  # Clase, Cita, Charla
    assert body["counts"]["grueso"] == 1
    assert body["counts"]["sin resolver"] == 1  # «x» sin lugar resuelto
    assert body["pendientes"] == [{"location": "x", "count": 1}]


def _series(title: str, first_day: date, start_time: time, place_id: int | None, rule: str) -> int:
    """Un maestro recurrente (como lo deja la consolidación): la serie empieza en `first_day`."""
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_consolidated "
                    "(user_id, title, starts_on, start_time, location, place_id, commitment, "
                    " recurrence, series_id) "
                    "VALUES (1, :t, :d, :st, 'salón 101 de la sede x', :p, 'confirmado', "
                    "        ARRAY[:rule], :sid) RETURNING id"
                ),
                {
                    "t": title,
                    "d": first_day,
                    "st": start_time,
                    "p": place_id,
                    "rule": rule,
                    "sid": f"memex:{title}",
                },
            ).scalar_one()
        )


def test_recurring_series_is_a_stop_on_every_occurrence() -> None:
    # Una clase de lunes a viernes que EMPEZÓ antes del rango: antes solo se veía (si acaso) en la
    # fecha de inicio de la serie; el mapa y la cobertura la perdían.
    campus = _place("Campus")
    _series(
        "Clase",
        date(2026, 10, 5),
        time(15, 10),
        campus,
        "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;UNTIL=20261023",
    )
    with connection() as c:
        it = itinerary(c, 1, start=date(2026, 10, 12), end=date(2026, 10, 18))
    assert [d.date.isoformat() for d in it.days] == [
        "2026-10-12",
        "2026-10-13",
        "2026-10-14",
        "2026-10-15",
        "2026-10-16",
    ]
    assert all(len(d.stops) == 1 and d.stops[0].title == "Clase" for d in it.days)
    assert it.counts["stops"] == 5 and it.places[0].visits == 5
