"""Plan del día: un tramo por compromiso con lugar, en dos modos, encadenando el calendario.

Desplazamientos S2 (docs/desplazamientos.md §2 y §3). Determinista salvo las llamadas al proveedor
de mapas, que pasan por una caché de viajes (`transport_trips`). Para cada día del horizonte:

1. Los compromisos del día con hora y lugar resuelto (no anuncios), en orden de hora.
2. El ORIGEN de cada tramo lo dice el calendario (decisión del dueño): el compromiso anterior
   con lugar; para el primero del día, el ancla «casa» si existe; si no, el tramo queda
   `sin_origen` (se muestra, no se inventa). Después de un vuelo no se sabe dónde está la
   persona: el siguiente tramo arranca sin origen.
3. Reglas sin red: mismo lugar → `mismo_lugar`; ciudad/país (`coarse`) → `grueso`; vuelo →
   «estar en el aeropuerto N min antes» sin ruta; < `walk_max_m` en línea recta → `a_pie` (a
   1,25 m/s). Lo demás es un `tramo` con DOS estimaciones: `uber` (carro con tráfico) y
   `transit` (transporte público con horarios, «llegar a las»).
4. `status` contra el compromiso anterior: `ok` si algún modo llega con colchón, `justo` si llega
   sin colchón, `no_llega` si ni el más rápido llega. La salida recomendada (`leave_at`) usa el
   modo MÁS LENTO que llega (si llegás en bus, llegás en Uber); si ninguno llega, el más rápido.
5. Un compromiso que ya empezó (`pasado`) no gasta llamadas: usa la caché si la hay.

Persiste en `transport_legs` (una fila por compromiso y fecha; la última corrida gana). El
dashboard, el resumen diario y el asistente LEEN con `read_plan`; nunca llaman a Maps.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.core.localtime import local_instant, local_iso
from memex.geo.client import (
    GeoNotFoundError,
    GeoPoint,
    GeoProvider,
    RouteProvider,
    RouteResult,
    TravelMode,
    haversine_m,
)
from memex.geo.places import PlaceRecord, fold, get_places, list_anchors
from memex.logging import get_logger
from memex.modules.calendar.domain import CalendarDomainReader, CalendarEvent
from memex.transport.config import TransportConfig

_log = get_logger("memex.transport.plan")

#: Modos del plan: nombre en la tabla → modo del proveedor. «uber» = carro con tráfico.
MODES: tuple[tuple[str, TravelMode], ...] = (
    ("uber", TravelMode.DRIVING),
    ("transit", TravelMode.TRANSIT),
)
WALK_MODE = "a_pie"
WALK_SPEED_MPS = 1.25

# Origen del tramo
ORIGIN_HOME = "casa"
ORIGIN_PREVIOUS = "anterior"
ORIGIN_NONE = "sin_origen"
# Clase de tramo
KIND_TRIP = "tramo"
KIND_WALK = "a_pie"
KIND_SAME_PLACE = "mismo_lugar"
KIND_FLIGHT = "vuelo"
KIND_COARSE = "grueso"
KIND_NO_ORIGIN = "sin_origen"
KIND_NO_ROUTE = "sin_ruta"
# Estado contra el compromiso anterior
STATUS_OK = "ok"
STATUS_TIGHT = "justo"
STATUS_LATE = "no_llega"
STATUS_NO_DATA = "sin_datos"
STATUS_PAST = "pasado"

_FLIGHT_RE = re.compile(r"\b(vuelo|flight|aeropuerto|airport)\b", re.IGNORECASE)
#: Cuánto antes de la hora de llegada deseada se asume que se sale, para pedir tráfico a Google
#: (la salida real depende de la duración, que es lo que se está pidiendo).
_NOMINAL_LEAD = timedelta(minutes=30)


@dataclass(frozen=True)
class ModeEstimate:
    duration_s: int
    distance_m: int | None
    leave_at: datetime
    arrival_at: datetime | None
    #: None sin compromiso anterior; si no, llega antes del inicio.
    fits: bool | None
    polyline: str | None = None
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "duration_s": self.duration_s,
            "distance_m": self.distance_m,
            "leave_at": self.leave_at.isoformat(),
            "arrival_at": self.arrival_at.isoformat() if self.arrival_at else None,
            "fits": self.fits,
            "polyline": self.polyline,
            "summary": self.summary,
        }


@dataclass
class Leg:
    event_id: int
    title: str
    event_start: datetime
    event_end: datetime | None
    dest: PlaceRecord
    origin: PlaceRecord | None
    origin_kind: str
    origin_event_id: int | None
    origin_title: str | None
    prev_end: datetime | None
    kind: str
    status: str
    buffer_s: int
    modes: dict[str, ModeEstimate] = field(default_factory=dict)
    recommended_mode: str | None = None

    @property
    def leave_at(self) -> datetime | None:
        if self.kind == KIND_FLIGHT:
            return self.modes[KIND_FLIGHT].leave_at if KIND_FLIGHT in self.modes else None
        if self.recommended_mode and self.recommended_mode in self.modes:
            return self.modes[self.recommended_mode].leave_at
        return None

    @property
    def travel_s(self) -> int | None:
        if self.recommended_mode and self.recommended_mode in self.modes:
            return self.modes[self.recommended_mode].duration_s
        return None


@dataclass
class DayPlan:
    date: date
    legs: list[Leg]
    #: Llamadas al proveedor que costó esta corrida (las demás salieron de la caché).
    calls: int = 0

    @property
    def conflicts(self) -> list[Leg]:
        """Choques de verdad: ni el modo más rápido llega desde el compromiso anterior."""
        return [
            lg for lg in self.legs if lg.status == STATUS_LATE and lg.origin_kind == ORIGIN_PREVIOUS
        ]


def is_flight(ev: CalendarEvent) -> bool:
    return bool(_FLIGHT_RE.search(f"{ev.title} {ev.location}"))


def slot_of(dt: datetime) -> int:
    """Franja de media hora del día de semana (0..335), en la hora local del instante."""
    return dt.weekday() * 48 + dt.hour * 2 + dt.minute // 30


def _point(p: PlaceRecord) -> GeoPoint:
    return GeoPoint(p.lat, p.lng)


def home_anchor(conn: Connection, user_id: int, name: str) -> PlaceRecord | None:
    """El ancla «casa» (por nombre, sin acentos ni mayúsculas); None si no se declaró."""
    for a in list_anchors(conn, user_id):
        if fold(str(a["name"])) == fold(name):
            return get_places(conn, user_id, [int(a["id"])]).get(int(a["id"]))
    return None


def day_events(conn: Connection, user_id: int, day: date) -> list[CalendarEvent]:
    """Los compromisos del día con hora y lugar resuelto, en orden de hora. Un anuncio no es un
    lugar al que la persona va; un todo-el-día no tiene hora de llegada."""
    reader = CalendarDomainReader(conn, user_id)
    out = [
        ev
        for ev in reader.events_in_range(day, day)
        if ev.commitment != "anuncio"
        and ev.start_time is not None
        and ev.place_id is not None
        and ev.starts_on <= day <= (ev.ends_on or ev.starts_on)
    ]
    out.sort(key=lambda e: (e.start_time or datetime.min.time(), e.event_id))
    return out


# ----- caché de viajes -------------------------------------------------------------------- #


def _cached_trip(
    conn: Connection, user_id: int, origin_id: int, dest_id: int, mode: str, slot: int
) -> tuple[RouteResult, datetime] | None:
    row = conn.execute(
        text(
            "SELECT duration_s, static_duration_s, distance_m, polyline, summary, computed_at "
            "FROM transport_trips WHERE user_id = :uid AND origin_place_id = :o "
            "AND dest_place_id = :d AND mode = :m AND slot = :s"
        ),
        {"uid": user_id, "o": origin_id, "d": dest_id, "m": mode, "s": slot},
    ).first()
    if row is None:
        return None
    result = RouteResult(
        duration_s=int(row.duration_s),
        distance_m=int(row.distance_m or 0),
        mode=dict(MODES).get(mode, TravelMode.DRIVING),
        static_duration_s=int(row.static_duration_s) if row.static_duration_s is not None else None,
        polyline=row.polyline,
        summary=str(row.summary or ""),
    )
    return result, row.computed_at


def _store_trip(
    conn: Connection,
    user_id: int,
    origin_id: int,
    dest_id: int,
    mode: str,
    slot: int,
    result: RouteResult,
    *,
    provider: str,
    now: datetime,
) -> None:
    conn.execute(
        text(
            """
            INSERT INTO transport_trips
              (user_id, origin_place_id, dest_place_id, mode, slot, duration_s, static_duration_s,
               distance_m, polyline, summary, provider, computed_at)
            VALUES (:uid, :o, :d, :m, :s, :dur, :sdur, :dist, :poly, :summary, :prov, :now)
            ON CONFLICT (user_id, origin_place_id, dest_place_id, mode, slot) DO UPDATE SET
              duration_s = EXCLUDED.duration_s, static_duration_s = EXCLUDED.static_duration_s,
              distance_m = EXCLUDED.distance_m, polyline = EXCLUDED.polyline,
              summary = EXCLUDED.summary, provider = EXCLUDED.provider,
              computed_at = EXCLUDED.computed_at
            """
        ),
        {
            "uid": user_id,
            "o": origin_id,
            "d": dest_id,
            "m": mode,
            "s": slot,
            "dur": result.duration_s,
            "sdur": result.static_duration_s,
            "dist": result.distance_m,
            "poly": result.polyline,
            "summary": result.summary,
            "prov": provider,
            "now": now,
        },
    )


async def _fetch_route(
    provider: GeoProvider,
    origin: GeoPoint,
    dest: GeoPoint,
    travel_mode: TravelMode,
    *,
    arrive_by: datetime,
    now: datetime,
) -> RouteResult:
    """Pide la ruta al proveedor: con trazado y horarios si implementa `RouteProvider`; si no,
    solo la duración (`travel_estimate`)."""
    depart = max(now + timedelta(seconds=60), arrive_by - _NOMINAL_LEAD)
    if isinstance(provider, RouteProvider):
        if travel_mode is TravelMode.TRANSIT:
            return await provider.route(origin, dest, mode=travel_mode, arrival_time=arrive_by)
        return await provider.route(origin, dest, mode=travel_mode, departure_time=depart)
    est = await provider.travel_estimate(origin, dest, mode=travel_mode, departure_time=depart)
    return RouteResult(
        duration_s=est.duration_in_traffic_s or est.duration_s,
        distance_m=est.distance_m,
        mode=travel_mode,
        static_duration_s=est.duration_s,
    )


class _TripCache:
    """Viajes por (origen, destino, modo, franja): la caché primero, el proveedor si venció."""

    def __init__(
        self,
        conn: Connection,
        user_id: int,
        provider: GeoProvider,
        cfg: TransportConfig,
        now: datetime,
    ) -> None:
        self._conn = conn
        self._uid = user_id
        self._provider = provider
        self._cfg = cfg
        self._now = now
        self.calls = 0

    async def get(
        self,
        origin: PlaceRecord,
        dest: PlaceRecord,
        mode: str,
        travel_mode: TravelMode,
        *,
        arrive_by: datetime,
    ) -> RouteResult | None:
        slot = slot_of(arrive_by.astimezone(self._cfg.tz))
        cached = _cached_trip(self._conn, self._uid, origin.id, dest.id, mode, slot)
        past = arrive_by <= self._now
        if cached is not None:
            result, computed_at = cached
            fresh = computed_at >= self._now - self._cfg.trip_cache
            if not past and arrive_by - self._now <= self._cfg.compute_window:
                # hoy, cerca de la salida: el tráfico de hace horas ya no vale
                fresh = fresh and computed_at >= self._now - self._cfg.refresh
            if fresh or past:
                return result
        if past:
            return None  # ya pasó: no se gasta en medir un viaje que no se va a hacer
        try:
            result = await _fetch_route(
                self._provider,
                _point(origin),
                _point(dest),
                travel_mode,
                arrive_by=arrive_by,
                now=self._now,
            )
        except GeoNotFoundError:
            _log.info("transport.plan.no_route", origin=origin.id, dest=dest.id, mode=mode)
            return None
        self.calls += 1
        _store_trip(
            self._conn, self._uid, origin.id, dest.id, mode, slot, result,
            provider=getattr(self._provider, "name", "?"), now=self._now,
        )  # fmt: skip
        return result


# ----- el plan ---------------------------------------------------------------------------- #


def _estimates(
    durations: dict[str, RouteResult],
    *,
    event_start: datetime,
    prev_end: datetime | None,
    buffer: timedelta,
) -> tuple[dict[str, ModeEstimate], str, str | None]:
    """Por modo: cuándo salir y si llega; el estado del tramo y el modo recomendado."""
    modes: dict[str, ModeEstimate] = {}
    for name, r in durations.items():
        dur = timedelta(seconds=r.duration_s)
        arrival = prev_end + dur if prev_end is not None else None
        fits = arrival <= event_start if arrival is not None else None
        modes[name] = ModeEstimate(
            duration_s=r.duration_s,
            distance_m=r.distance_m or None,
            leave_at=event_start - dur - buffer,
            arrival_at=arrival,
            fits=fits,
            polyline=r.polyline,
            summary=r.summary,
        )
    if not modes:
        return modes, STATUS_NO_DATA, None
    slowest = max(modes, key=lambda m: modes[m].duration_s)
    if prev_end is None:
        return modes, STATUS_OK, slowest
    with_buffer = [
        m
        for m, e in modes.items()
        if e.arrival_at is not None and e.arrival_at + buffer <= event_start
    ]
    if with_buffer:
        return modes, STATUS_OK, max(with_buffer, key=lambda m: modes[m].duration_s)
    on_time = [m for m, e in modes.items() if e.fits]
    if on_time:
        return modes, STATUS_TIGHT, max(on_time, key=lambda m: modes[m].duration_s)
    return modes, STATUS_LATE, min(modes, key=lambda m: modes[m].duration_s)


async def plan_day(
    conn: Connection,
    user_id: int,
    day: date,
    *,
    cfg: TransportConfig,
    provider: GeoProvider,
    now: datetime,
) -> DayPlan:
    """Calcula y persiste el plan de `day`. Las llamadas al proveedor pasan por la caché; un
    compromiso que ya empezó no gasta. Quien llama commitea (`with connection()`)."""
    events = day_events(conn, user_id, day)
    places = get_places(conn, user_id, (int(ev.place_id) for ev in events if ev.place_id))
    home = home_anchor(conn, user_id, cfg.home_name)
    trips = _TripCache(conn, user_id, provider, cfg, now)
    buffer_s = int(cfg.buffer.total_seconds())

    legs: list[Leg] = []
    prev: Leg | None = None  # último compromiso con un lugar desde el que se puede salir
    for ev in events:
        dest = places.get(int(ev.place_id or 0))
        if dest is None:
            continue
        start = local_instant(day, ev.start_time, cfg.tz)
        end = local_instant(day, ev.end_time, cfg.tz) if ev.end_time else None
        if end is not None and end < start:
            end = None

        def new_leg(
            *,
            kind: str,
            status: str,
            origin: PlaceRecord | None = None,
            origin_kind: str = ORIGIN_NONE,
            origin_event_id: int | None = None,
            origin_title: str | None = None,
            prev_end: datetime | None = None,
            _ev: CalendarEvent = ev,
            _start: datetime = start,
            _end: datetime | None = end,
            _dest: PlaceRecord = dest,
        ) -> Leg:
            return Leg(
                event_id=_ev.event_id,
                title=_ev.title,
                event_start=_start,
                event_end=_end,
                dest=_dest,
                origin=origin,
                origin_kind=origin_kind,
                origin_event_id=origin_event_id,
                origin_title=origin_title,
                prev_end=prev_end,
                kind=kind,
                status=status,
                buffer_s=buffer_s,
            )

        if dest.coarse:
            legs.append(new_leg(kind=KIND_COARSE, status=STATUS_NO_DATA))
            continue
        if is_flight(ev):
            leave = start - cfg.airport_buffer
            if prev is not None:
                leg = new_leg(
                    kind=KIND_FLIGHT,
                    status=STATUS_PAST if start <= now else STATUS_OK,
                    origin=prev.dest,
                    origin_kind=ORIGIN_PREVIOUS,
                    origin_event_id=prev.event_id,
                    origin_title=prev.title,
                )
            else:
                leg = new_leg(
                    kind=KIND_FLIGHT,
                    status=STATUS_PAST if start <= now else STATUS_OK,
                    origin=home,
                    origin_kind=ORIGIN_HOME if home else ORIGIN_NONE,
                )
            leg.modes[KIND_FLIGHT] = ModeEstimate(
                duration_s=int(cfg.airport_buffer.total_seconds()),
                distance_m=None,
                leave_at=leave,
                arrival_at=None,
                fits=None,
            )
            leg.recommended_mode = KIND_FLIGHT
            legs.append(leg)
            prev = None  # después de volar no se sabe dónde queda la persona
            continue

        if prev is not None:
            prev_end: datetime | None = prev.event_end or prev.event_start
            leg = new_leg(
                kind=KIND_TRIP,
                status=STATUS_NO_DATA,
                origin=prev.dest,
                origin_kind=ORIGIN_PREVIOUS,
                origin_event_id=prev.event_id,
                origin_title=prev.title,
                prev_end=prev_end,
            )
            origin = prev.dest
        elif home is not None:
            prev_end = None
            leg = new_leg(
                kind=KIND_TRIP, status=STATUS_NO_DATA, origin=home, origin_kind=ORIGIN_HOME
            )
            origin = home
        else:
            leg = new_leg(kind=KIND_NO_ORIGIN, status=STATUS_NO_DATA)
            legs.append(leg)
            prev = leg
            continue
        legs.append(leg)
        prev = leg
        if origin.id == dest.id:
            leg.kind, leg.status = KIND_SAME_PLACE, STATUS_OK
            continue

        arrive_by = start - cfg.buffer
        past = start <= now
        durations: dict[str, RouteResult] = {}
        dist = haversine_m(_point(origin), _point(dest))
        if dist <= cfg.walk_max_m:
            leg.kind = KIND_WALK
            durations[WALK_MODE] = RouteResult(
                duration_s=int(dist / WALK_SPEED_MPS), distance_m=int(dist), mode=TravelMode.WALKING
            )
        else:
            for mode, travel_mode in MODES:
                r = await trips.get(origin, dest, mode, travel_mode, arrive_by=arrive_by)
                if r is not None:
                    durations[mode] = r
            if not durations and not past:
                leg.kind = KIND_NO_ROUTE
        leg.modes, leg.status, leg.recommended_mode = _estimates(
            durations, event_start=start, prev_end=prev_end, buffer=cfg.buffer
        )
        if past:
            leg.status = STATUS_PAST  # ya empezó: se muestra lo que haya, no se mide más

    _persist(conn, user_id, day, legs, now=now)
    plan = DayPlan(date=day, legs=legs, calls=trips.calls)
    _log.info(
        "transport.plan.day",
        user_id=user_id,
        day=day.isoformat(),
        legs=len(legs),
        calls=trips.calls,
        conflicts=len(plan.conflicts),
    )
    return plan


def _persist(conn: Connection, user_id: int, day: date, legs: list[Leg], *, now: datetime) -> None:
    for lg in legs:
        conn.execute(
            text(
                """
                INSERT INTO transport_legs
                  (user_id, event_id, plan_date, event_start, event_end, dest_place_id,
                   origin_place_id, origin_kind, origin_event_id, prev_end, kind, status, buffer_s,
                   travel_s, leave_at, recommended_mode, modes, computed_at)
                VALUES (:uid, :eid, :day, :start, :end, :dest, :origin, :okind, :oevent, :prev_end,
                        :kind, :status, :buffer, :travel, :leave, :rec, CAST(:modes AS jsonb), :now)
                ON CONFLICT (user_id, event_id, plan_date) DO UPDATE SET
                  event_start = EXCLUDED.event_start, event_end = EXCLUDED.event_end,
                  dest_place_id = EXCLUDED.dest_place_id,
                  origin_place_id = EXCLUDED.origin_place_id,
                  origin_kind = EXCLUDED.origin_kind, origin_event_id = EXCLUDED.origin_event_id,
                  prev_end = EXCLUDED.prev_end, kind = EXCLUDED.kind, status = EXCLUDED.status,
                  buffer_s = EXCLUDED.buffer_s, travel_s = EXCLUDED.travel_s,
                  leave_at = EXCLUDED.leave_at, recommended_mode = EXCLUDED.recommended_mode,
                  modes = EXCLUDED.modes, computed_at = EXCLUDED.computed_at
                """
            ),
            {
                "uid": user_id,
                "eid": lg.event_id,
                "day": day,
                "start": lg.event_start,
                "end": lg.event_end,
                "dest": lg.dest.id,
                "origin": lg.origin.id if lg.origin else None,
                "okind": lg.origin_kind,
                "oevent": lg.origin_event_id,
                "prev_end": lg.prev_end,
                "kind": lg.kind,
                "status": lg.status,
                "buffer": lg.buffer_s,
                "travel": lg.travel_s,
                "leave": lg.leave_at,
                "rec": lg.recommended_mode,
                "modes": json.dumps({k: v.to_dict() for k, v in lg.modes.items()}),
                "now": now,
            },
        )
    conn.execute(
        text(
            "DELETE FROM transport_legs WHERE user_id = :uid AND plan_date = :day "
            "AND NOT (event_id = ANY(:keep))"
        ),
        {"uid": user_id, "day": day, "keep": [lg.event_id for lg in legs]},
    )


# ----- lectura (dashboard, resumen, asistente) -------------------------------------------- #


def read_plan(conn: Connection, user_id: int, day: date) -> list[dict[str, Any]]:
    """Los tramos persistidos de `day`, en orden de hora, con títulos y lugares. Solo DB."""
    rows = (
        conn.execute(
            text(
                """
                SELECT l.event_id, l.plan_date, l.event_start, l.event_end, l.origin_kind,
                       l.origin_event_id, l.prev_end, l.kind, l.status, l.buffer_s, l.travel_s,
                       l.leave_at, l.recommended_mode, l.modes, l.computed_at,
                       c.title,
                       dp.id AS dest_id, dp.name AS dest_name, dp.formatted_address AS dest_address,
                       dp.lat AS dest_lat, dp.lng AS dest_lng,
                       op.id AS origin_id, op.name AS origin_name, op.lat AS origin_lat,
                       op.lng AS origin_lng, oc.title AS origin_title
                FROM transport_legs l
                JOIN mod_calendar_consolidated c ON c.id = l.event_id
                JOIN geo_places dp ON dp.id = l.dest_place_id
                LEFT JOIN geo_places op ON op.id = l.origin_place_id
                LEFT JOIN mod_calendar_consolidated oc ON oc.id = l.origin_event_id
                WHERE l.user_id = :uid AND l.plan_date = :day
                ORDER BY l.event_start, l.id
                """
            ),
            {"uid": user_id, "day": day},
        )
        .mappings()
        .all()
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        modes = r["modes"] if isinstance(r["modes"], dict) else json.loads(r["modes"] or "{}")
        out.append(
            {
                "event_id": int(r["event_id"]),
                "title": r["title"],
                "date": r["plan_date"].isoformat(),
                "event_start": local_iso(r["event_start"]),
                "event_end": local_iso(r["event_end"]) if r["event_end"] else None,
                "origin_kind": r["origin_kind"],
                "origin": (
                    {
                        "id": int(r["origin_id"]),
                        "name": r["origin_name"],
                        "lat": float(r["origin_lat"]),
                        "lng": float(r["origin_lng"]),
                        "event_id": int(r["origin_event_id"]) if r["origin_event_id"] else None,
                        "title": r["origin_title"],
                    }
                    if r["origin_id"] is not None
                    else None
                ),
                "prev_end": local_iso(r["prev_end"]) if r["prev_end"] else None,
                "dest": {
                    "id": int(r["dest_id"]),
                    "name": r["dest_name"],
                    "address": r["dest_address"],
                    "lat": float(r["dest_lat"]),
                    "lng": float(r["dest_lng"]),
                },
                "kind": r["kind"],
                "status": r["status"],
                "buffer_s": int(r["buffer_s"]),
                "travel_s": int(r["travel_s"]) if r["travel_s"] is not None else None,
                "leave_at": local_iso(r["leave_at"]) if r["leave_at"] else None,
                "recommended_mode": r["recommended_mode"],
                "modes": modes,
                "computed_at": local_iso(r["computed_at"]),
            }
        )
    return out
