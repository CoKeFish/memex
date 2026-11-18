"""Orquestación del daemon de transporte: cruza calendario + ubicación + tiempo de viaje.

Tres capas:

- `find_next_event` — el próximo evento del calendario con hora y coordenadas (determinista, DB).
- `assess_next_arrival` — añade la ubicación actual (`StoredLocationSource`) y el tiempo de viaje
  (`estimate_trip_from_source`); devuelve el veredicto. Solo CONSULTA (no emite); endpoint y CLI.
- `run_transport_for_user` — encima de la consulta, EMITE un aviso por el seam `Notifier` cuando hay
  que salir (`LEAVE_NOW`/`LATE`). La usa el daemon.

Los errores "reales" del proveedor (`GeoProviderError`/`GeoQuotaError`) NO se atrapan acá: suben al
wrapper del job, que es best-effort. Sí se traducen a veredicto los vacíos legítimos: sin ubicación
(`LocationUnavailableError`) y sin ruta (`GeoNotFoundError`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from memex.db import connection
from memex.geo.client import GeoNotFoundError, GeoPoint, GeoProvider, TravelMode, haversine_m
from memex.geo.domain import LocationUnavailableError, StoredLocationSource
from memex.geo.service import estimate_trip_from_source
from memex.geo.store import latest_ping
from memex.modules.calendar.domain import CalendarDomainReader, CalendarEvent
from memex.notifications import Notification, Notifier
from memex.transport.config import TransportConfig
from memex.transport.reachability import (
    ArrivalAssessment,
    ArrivalVerdict,
    assess_arrival,
)


@dataclass(frozen=True)
class NextArrivalResult:
    """El próximo evento + su veredicto de llegada. `reason` explica un veredicto no-numérico
    (`too_far`/`no_location`/`no_route`); es None cuando se calculó un viaje de verdad."""

    event_id: int
    title: str
    destination: GeoPoint
    event_start: datetime
    assessment: ArrivalAssessment
    reason: str | None = None


@dataclass
class TransportStats:
    """Roll-up de una corrida del daemon para un user (serializable a `worker_runs`)."""

    checked: int = 0  # 1 si había un próximo evento que evaluar
    notified: int = 0  # 1 si se emitió un aviso
    verdict: str = "none"
    reason: str = ""


def find_next_event(
    conn: Connection, user_id: int, *, now: datetime, cfg: TransportConfig
) -> tuple[CalendarEvent, datetime, GeoPoint] | None:
    """El próximo evento (más cercano a `now`) con hora y coordenadas, dentro del horizonte.

    Omite los eventos sin `start_time` (todo-el-día) o sin coords: no se puede medir "¿llego?" sin
    destino ni hora. El inicio se hace aware con `cfg.tz` (la hora del calendario es local).
    Devuelve también el `GeoPoint` destino ya validado.
    """
    reader = CalendarDomainReader(conn, user_id)
    horizon_end = now + cfg.horizon
    best: tuple[CalendarEvent, datetime, GeoPoint] | None = None
    for ev in reader.events_in_range(now.date(), horizon_end.date()):
        if ev.commitment == "anuncio":  # un anuncio no es un lugar al que la persona va
            continue
        if ev.start_time is None or ev.geo_lat is None or ev.geo_lng is None:
            continue
        event_start = datetime.combine(ev.starts_on, ev.start_time, tzinfo=cfg.tz)
        if not (now < event_start <= horizon_end):
            continue
        if best is None or event_start < best[1]:
            best = (ev, event_start, GeoPoint(ev.geo_lat, ev.geo_lng))
    return best


@dataclass(frozen=True)
class _Calculo:
    """El último viaje calculado hacia un evento: cuándo, desde dónde y cuánto daba."""

    at: datetime
    origen: GeoPoint
    travel_s: int


#: Cada cuánto se recalcula el viaje aunque nada cambie (el tráfico cambia).
_RECALCULO = timedelta(minutes=30)
#: Cerca de la hora de salir se recalcula en cada pasada del job (cada 10 min).
_CERCA_DE_SALIR = timedelta(minutes=20)
#: Lo calculado por el job, por (user, evento). En memoria del proceso del scheduler: si se
#: reinicia, la siguiente pasada recalcula y listo.
_MEMORIA: dict[tuple[int, int], _Calculo] = {}


def _sirve(
    calc: _Calculo, *, aqui: GeoPoint, leave_by: datetime, now: datetime, cfg: TransportConfig
) -> bool:
    """¿Vale el viaje ya calculado? Sí, mientras sea reciente, la persona siga en el mismo lugar y
    falte rato para salir."""
    return (
        now - calc.at < _RECALCULO
        and haversine_m(calc.origen, aqui) < cfg.moving_min_m
        and leave_by - now > _CERCA_DE_SALIR
    )


async def assess_next_arrival(
    *,
    user_id: int,
    provider: GeoProvider,
    cfg: TransportConfig,
    now: datetime,
    memoria: dict[tuple[int, int], _Calculo] | None = None,
) -> NextArrivalResult | None:
    """Evalúa la llegada al próximo evento. None si no hay ninguno con hora+lugar en el horizonte.

    No emite nada (es la consulta que comparten endpoint y CLI). Eventos más lejanos que
    `compute_window` no gastan una llamada a Maps (el tráfico de ahora no predice el de dentro de
    horas): se reportan ON_TIME con `reason="too_far"`. Con `memoria` (el job), el viaje no se
    vuelve a pedir a Maps mientras siga valiendo (ver `_sirve`).
    """
    with connection() as conn:
        nxt = find_next_event(conn, user_id, now=now, cfg=cfg)
    if nxt is None:
        return None
    event, event_start, destination = nxt

    if event_start - now > cfg.compute_window:
        return _result(event, event_start, destination, _on_time_far(event_start, cfg), "too_far")

    fix = None
    if memoria is not None:
        with connection() as conn:
            fix = latest_ping(conn, user_id=user_id)
        calc = memoria.get((user_id, event.event_id))
        if fix is not None and calc is not None:
            reusado = _evaluar(now, event_start, calc.travel_s, cfg)
            assert reusado.leave_by is not None
            if _sirve(calc, aqui=fix.point, leave_by=reusado.leave_by, now=now, cfg=cfg):
                return _result(event, event_start, destination, reusado, "reusado")

    source = StoredLocationSource(user_id)
    try:
        estimate = await estimate_trip_from_source(
            provider, source, destination, mode=cfg.mode, departure_time=now
        )
    except LocationUnavailableError:
        return _result(
            event, event_start, destination, _unknown(now, event_start, cfg), "no_location"
        )
    except GeoNotFoundError:
        return _result(event, event_start, destination, _unknown(now, event_start, cfg), "no_route")

    travel = (
        estimate.duration_in_traffic_s
        if estimate.duration_in_traffic_s is not None
        else estimate.duration_s
    )
    if memoria is not None and fix is not None:
        memoria[(user_id, event.event_id)] = _Calculo(at=now, origen=fix.point, travel_s=travel)
    return _result(event, event_start, destination, _evaluar(now, event_start, travel, cfg), None)


def _evaluar(
    now: datetime, event_start: datetime, travel: int, cfg: TransportConfig
) -> ArrivalAssessment:
    return assess_arrival(
        now=now,
        event_start=event_start,
        travel_seconds=travel,
        buffer=cfg.buffer,
        lead_window=cfg.lead_window,
        mode=cfg.mode,
        prep=_prep(cfg),
    )


async def run_transport_for_user(
    *,
    user_id: int,
    provider: GeoProvider,
    notifier: Notifier,
    cfg: TransportConfig,
    now: datetime,
) -> TransportStats:
    """Evalúa y, si hay que salir (`LEAVE_NOW`/`LATE`), emite un aviso por el seam `Notifier`.

    Si la persona ya se va acercando al lugar, no se recalcula ni se avisa: va en camino. Si se
    mueve hacia otro lado, se sigue mirando (y se recalcula desde donde esté)."""
    with connection() as conn:
        nxt = find_next_event(conn, user_id, now=now, cfg=cfg)
        if nxt is not None and acercandose(conn, user_id, nxt[2], now=now, cfg=cfg):
            return TransportStats(checked=1, verdict="en_camino", reason="en_camino")
    result = await assess_next_arrival(
        user_id=user_id, provider=provider, cfg=cfg, now=now, memoria=_MEMORIA
    )
    if result is None:
        return TransportStats(checked=0, verdict="none", reason="no_event")
    assessment = result.assessment
    stats = TransportStats(checked=1, verdict=assessment.verdict.value, reason=result.reason or "")
    if assessment.verdict in (ArrivalVerdict.LEAVE_NOW, ArrivalVerdict.LATE):
        leave_by = assessment.leave_by
        assert leave_by is not None  # invariante: LEAVE_NOW/LATE siempre traen leave_by
        await notifier.notify(
            _build_notification(user_id=user_id, result=result, leave_by=leave_by, now=now, cfg=cfg)
        )
        stats.notified = 1
    return stats


def _prep(cfg: TransportConfig) -> timedelta:
    """En carro hay que esperar a que llegue (Uber/taxi); a pie o en bus no."""
    return cfg.pickup if cfg.mode is TravelMode.DRIVING else timedelta(0)


def acercandose(
    conn: Connection, user_id: int, destino: GeoPoint, *, now: datetime, cfg: TransportConfig
) -> bool:
    """¿Va en camino? Con los puntos del celular de la ventana reciente: el último está al menos
    `moving_min_m` más cerca del destino que el primero. Moverse hacia otro lado no cuenta; sin
    puntos suficientes no se sabe → False (se avisa: mejor un aviso de más que llegar tarde)."""
    rows = conn.execute(
        text(
            "SELECT lat, lng FROM geo_location_pings "
            "WHERE user_id = :u AND captured_at > :desde AND captured_at <= :hasta "
            "ORDER BY captured_at"
        ),
        {"u": user_id, "desde": now - cfg.moving_window, "hasta": now + timedelta(minutes=1)},
    ).all()
    if len(rows) < 2:
        return False
    antes = haversine_m(GeoPoint(float(rows[0][0]), float(rows[0][1])), destino)
    ahora = haversine_m(GeoPoint(float(rows[-1][0]), float(rows[-1][1])), destino)
    return antes - ahora >= cfg.moving_min_m


def _result(
    event: CalendarEvent,
    event_start: datetime,
    destination: GeoPoint,
    assessment: ArrivalAssessment,
    reason: str | None,
) -> NextArrivalResult:
    return NextArrivalResult(
        event_id=event.event_id,
        title=event.title,
        destination=destination,
        event_start=event_start,
        assessment=assessment,
        reason=reason,
    )


def _unknown(now: datetime, event_start: datetime, cfg: TransportConfig) -> ArrivalAssessment:
    """Veredicto UNKNOWN (no se pudo medir el viaje): sin ubicación o sin ruta."""
    return assess_arrival(
        now=now,
        event_start=event_start,
        travel_seconds=None,
        buffer=cfg.buffer,
        lead_window=cfg.lead_window,
        mode=cfg.mode,
    )


def _on_time_far(event_start: datetime, cfg: TransportConfig) -> ArrivalAssessment:
    """Veredicto para eventos lejanos: vas bien (ON_TIME) y ni se calcula el viaje todavía."""
    return ArrivalAssessment(
        verdict=ArrivalVerdict.ON_TIME,
        leave_by=None,
        arrival_deadline=event_start,
        travel_seconds=None,
        slack_seconds=None,
        mode=cfg.mode,
    )


def _build_notification(
    *,
    user_id: int,
    result: NextArrivalResult,
    leave_by: datetime,
    now: datetime,
    cfg: TransportConfig | None = None,
) -> Notification:
    assessment = result.assessment
    viaje = round((assessment.travel_seconds or 0) / 60)
    espera = round(_prep(cfg).total_seconds() / 60) if cfg is not None else 0
    como = f"~{viaje} min de viaje" + (f" + ~{espera} para que llegue el carro" if espera else "")
    if assessment.verdict is ArrivalVerdict.LATE:
        severity = "critica"
        title = f"Vas tarde a «{result.title}»"
        body = (
            f"Había que salir a las {leave_by:%H:%M} para llegar a las "
            f"{result.event_start:%H:%M} ({como}). Sal ya."
        )
    else:  # LEAVE_NOW
        severity = "alta"
        title = f"Hora de salir hacia «{result.title}»"
        body = (
            f"Sal a más tardar a las {leave_by:%H:%M} para llegar a las "
            f"{result.event_start:%H:%M}: {como}."
        )
    payload: dict[str, Any] = {
        "event_id": result.event_id,
        "verdict": assessment.verdict.value,
        "leave_by": leave_by.isoformat(),
        "travel_seconds": assessment.travel_seconds,
        "event_start": result.event_start.isoformat(),
    }
    return Notification(
        kind="transport.leave_by",
        severity=severity,
        title=title,
        body=body,
        dedup_key=f"transport:{user_id}:{result.event_id}:{assessment.verdict.value}",
        created_at=now,
        user_id=user_id,
        payload=payload,
        deep_link="/app/agenda",
        # Vencimiento natural: una vez empezado el evento, "salí hacia él" ya no aplica.
        expires_at=result.event_start,
    )
