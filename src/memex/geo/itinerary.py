"""Recorrido por día: dónde dice el calendario que la persona estuvo o va a estar.

Lo que pinta el mapa del dashboard (`/mapa`): para un rango de fechas, los compromisos
consolidados con lugar resuelto, agrupados por día y en orden de hora — cada día es un recorrido
(casa → clase → cita). NO es GPS: es lo que el calendario declara (un compromiso con lugar físico =
POSIBILIDAD de presencia, doctrina geo); cuando existan pings, la traza real se superpone.

Los lugares gruesos (ciudad/país) viajan con su marca: el mapa los muestra pero no los une en el
recorrido salvo que el dueño lo pida. Las anclas (casa, universidad) se listan aunque no tengan
compromisos en el rango, para que el mapa siempre muestre las referencias.

Lee el calendario por su handle de dominio (`CalendarDomainReader`), que EXPANDE las series
recurrentes: una clase de lunes a viernes es una parada cada día, no una sola fila en la fecha en
que empezó la serie (error que dejó invisibles las clases hasta el 2026-10-14). Inventario, geo no
escribe en el calendario.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.geo.places import ANCHOR_SOURCE, get_places
from memex.modules.calendar.domain import CalendarDomainReader, CalendarEvent


def sort_key(ev: CalendarEvent) -> tuple[date, bool, time, int]:
    """Fecha, hora (los sin hora al final) e id: el orden del recorrido."""
    return (ev.starts_on, ev.start_time is None, ev.start_time or time.min, ev.event_id)


@dataclass(frozen=True)
class Stop:
    event_id: int
    title: str
    start_time: time | None
    end_time: time | None
    location: str
    commitment: str
    place_id: int
    place_name: str
    place_address: str
    lat: float
    lng: float
    coarse: bool


@dataclass(frozen=True)
class ItineraryDay:
    date: date
    stops: list[Stop]


@dataclass(frozen=True)
class PlaceSummary:
    id: int
    name: str
    address: str
    lat: float
    lng: float
    coarse: bool
    source: str
    #: Cuántos compromisos del rango caen en este lugar (0 para un ancla sin compromisos).
    visits: int


@dataclass(frozen=True)
class Itinerary:
    start: date
    end: date
    days: list[ItineraryDay]
    places: list[PlaceSummary]
    counts: dict[str, int] = field(default_factory=dict)
    #: Trazado de cada par origen→destino del recorrido (`geo.shapes`): clave «origen-destino» →
    #: {kind: ruta|vuelo|recta|pendiente, polyline}. Lo llena el API; vacío = rectas.
    shapes: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "counts": dict(self.counts),
            "shapes": dict(self.shapes),
            "days": [
                {
                    "date": d.date.isoformat(),
                    "stops": [
                        {
                            "event_id": s.event_id,
                            "title": s.title,
                            "start_time": s.start_time.isoformat() if s.start_time else None,
                            "end_time": s.end_time.isoformat() if s.end_time else None,
                            "location": s.location,
                            "commitment": s.commitment,
                            "place_id": s.place_id,
                            "place_name": s.place_name,
                            "place_address": s.place_address,
                            "lat": s.lat,
                            "lng": s.lng,
                            "coarse": s.coarse,
                        }
                        for s in d.stops
                    ],
                }
                for d in self.days
            ],
            "places": [
                {
                    "id": p.id,
                    "name": p.name,
                    "address": p.address,
                    "lat": p.lat,
                    "lng": p.lng,
                    "coarse": p.coarse,
                    "source": p.source,
                    "visits": p.visits,
                }
                for p in self.places
            ],
        }


def itinerary(conn: Connection, user_id: int, *, start: date, end: date) -> Itinerary:
    """Los compromisos con lugar resuelto en `[start, end]`, por día y en orden de hora, más el
    catálogo de lugares que aparecen (y las anclas, siempre)."""
    events = sorted(
        (
            ev
            for ev in CalendarDomainReader(conn, user_id).events_in_range(start, end)
            if ev.place_id is not None and start <= ev.starts_on <= end
        ),
        key=sort_key,
    )
    catalog = get_places(conn, user_id, (int(ev.place_id) for ev in events if ev.place_id))
    days: list[ItineraryDay] = []
    visits: dict[int, int] = {}
    stops_total = 0
    for ev in events:
        place = catalog.get(int(ev.place_id or 0))
        if place is None:
            continue
        stop = Stop(
            event_id=ev.event_id,
            title=ev.title,
            start_time=ev.start_time,
            end_time=ev.end_time,
            location=ev.location,
            commitment=ev.commitment,
            place_id=place.id,
            place_name=place.name,
            place_address=place.formatted_address,
            lat=place.lat,
            lng=place.lng,
            coarse=place.coarse,
        )
        stops_total += 1
        visits[stop.place_id] = visits.get(stop.place_id, 0) + 1
        if days and days[-1].date == ev.starts_on:
            days[-1].stops.append(stop)
        else:
            days.append(ItineraryDay(date=ev.starts_on, stops=[stop]))

    place_rows = conn.execute(
        text(
            """
            SELECT id, name, formatted_address, lat, lng, coarse, source
            FROM geo_places
            WHERE user_id = :uid AND (id = ANY(:ids) OR source = :anchor)
            ORDER BY (source = :anchor) DESC, id
            """
        ),
        {"uid": user_id, "ids": list(visits), "anchor": ANCHOR_SOURCE},
    ).all()
    places = [
        PlaceSummary(
            id=int(p.id),
            name=str(p.name),
            address=str(p.formatted_address or ""),
            lat=float(p.lat),
            lng=float(p.lng),
            coarse=bool(p.coarse),
            source=str(p.source),
            visits=visits.get(int(p.id), 0),
        )
        for p in place_rows
    ]
    counts = {
        "stops": stops_total,
        "days": len(days),
        "places": len(places),
        "coarse_stops": sum(1 for d in days for s in d.stops if s.coarse),
    }
    return Itinerary(start=start, end=end, days=days, places=places, counts=counts)
