"""Cobertura de destinos: de los compromisos próximos, cuáles tienen un lugar con coordenadas.

Es la vista que le dice al dueño QUÉ falta para que el plan del día pueda calcular tramos
(docs/desplazamientos.md, capa «destino»): cada compromiso con lugar queda en uno de cinco
estados, y los textos sin resolver se agrupan para crear el ancla o alias que falta. No adivina
(doctrina geo: lugares precisos) y no llama a ningún proveedor: lee lo que la consolidación dejó.

Lee el calendario por su handle de dominio (`CalendarDomainReader`), que EXPANDE las series
recurrentes: una clase de lunes a viernes sin lugar resuelto cuenta como «sin resolver» cada día
que ocurre (antes la serie solo se veía en la fecha en que empezó y la cobertura la omitía).
Inventario: geo sigue sin escribir en el calendario.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from typing import Any

from sqlalchemy.engine import Connection

from memex.geo.itinerary import sort_key
from memex.geo.places import fold, get_places, is_placeholder_location, is_virtual_location
from memex.modules.calendar.domain import CalendarDomainReader

#: Estados de un compromiso respecto de su destino.
RESUELTO = "resuelto"  # lugar con coordenadas precisas → el plan le calcula tramo
GRUESO = "grueso"  # ciudad/país: se sabe dónde, no a qué sitio
VIRTUAL = "virtual"  # enlace o reunión remota: no hay viaje
SIN_LUGAR = "sin lugar"  # el compromiso no dice dónde
SIN_RESOLVER = "sin resolver"  # hay texto pero nadie lo conoce: falta ancla/alias (o Maps)

STATUSES = (RESUELTO, GRUESO, VIRTUAL, SIN_LUGAR, SIN_RESOLVER)


@dataclass(frozen=True)
class CoverageRow:
    title: str
    starts_on: date
    start_time: time | None
    location: str
    status: str
    place_name: str | None


@dataclass(frozen=True)
class CoverageReport:
    start: date
    days: int
    rows: list[CoverageRow]
    #: Textos sin resolver agrupados por forma comparable: (texto tal como aparece, cuántas veces).
    pendientes: list[tuple[str, int]]
    counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": self.start.isoformat(),
            "days": self.days,
            "counts": dict(self.counts),
            "rows": [
                {
                    "title": r.title,
                    "starts_on": r.starts_on.isoformat(),
                    "start_time": r.start_time.isoformat() if r.start_time else None,
                    "location": r.location,
                    "status": r.status,
                    "place_name": r.place_name,
                }
                for r in self.rows
            ],
            "pendientes": [{"location": loc, "count": n} for loc, n in self.pendientes],
        }


def _status(location: str, place_id: int | None, coarse: bool) -> str:
    if not location.strip() or is_placeholder_location(location):
        return SIN_LUGAR
    if is_virtual_location(location):
        return VIRTUAL
    if place_id is None:
        return SIN_RESOLVER
    return GRUESO if coarse else RESUELTO


def coverage(conn: Connection, user_id: int, *, start: date, days: int) -> CoverageReport:
    """Los compromisos de `[start, start + days]` con su estado de destino, en orden de fecha."""
    end = start + timedelta(days=days)
    events = sorted(
        (
            ev
            for ev in CalendarDomainReader(conn, user_id).events_in_range(start, end)
            if start <= ev.starts_on <= end
        ),
        key=sort_key,
    )
    catalog = get_places(conn, user_id, (ev.place_id for ev in events if ev.place_id is not None))
    out: list[CoverageRow] = []
    counts: Counter[str] = Counter({s: 0 for s in STATUSES})
    pending_count: Counter[str] = Counter()
    pending_sample: dict[str, str] = {}
    for ev in events:
        place = catalog.get(ev.place_id) if ev.place_id is not None else None
        loc = ev.location
        status = _status(loc, place.id if place else None, bool(place and place.coarse))
        counts[status] += 1
        if status == SIN_RESOLVER:
            key = fold(loc)
            pending_count[key] += 1
            pending_sample.setdefault(key, loc.strip())
        out.append(
            CoverageRow(
                title=ev.title,
                starts_on=ev.starts_on,
                start_time=ev.start_time,
                location=loc,
                status=status,
                place_name=place.name if place else None,
            )
        )
    pendientes = sorted(
        ((pending_sample[k], n) for k, n in pending_count.items()),
        key=lambda item: (-item[1], item[0]),
    )
    return CoverageReport(start=start, days=days, rows=out, pendientes=pendientes, counts=counts)
