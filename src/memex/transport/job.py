"""Wrappers de transporte para el scheduler: arman el contexto y corren una pasada.

- `run_transport_check` — el daemon reactivo «¿llego a tiempo?» (próximo evento + ubicación).
- `run_transport_plan` — el plan del día (S2): tramos de hoy y mañana + avisos de choque
  (`transport.conflicto`, uno por compromiso y día, idempotente por `dedup_key`).

Adaptan `run_transport_for_user`/`plan_horizon` a la firma uniforme del Job (`async (user_id) ->
stats`): construyen `cfg`/`now`/`provider`/`notifier`, delegan y cierran el provider. Best-effort
ante errores del proveedor de mapas (`GeoError`): los loguea y devuelve stats con la razón, sin
tumbar el daemon (calca `run_calendar_cycle`). El `Notifier` sale de `build_notifier()`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from memex.db import connection
from memex.geo.client import GeoError, GeoProvider
from memex.geo.providers import build_provider_from_env
from memex.logging import get_logger
from memex.notifications import Notification, Notifier, build_notifier
from memex.transport.config import TransportConfig
from memex.transport.plan import DayPlan, Leg, plan_day
from memex.transport.service import TransportStats, run_transport_for_user

_log = get_logger("memex.transport.job")


@dataclass
class PlanStats:
    """Roll-up de una corrida del plan del día (serializable a `worker_runs`)."""

    days: int = 0
    legs: int = 0
    calls: int = 0  # llamadas al proveedor (el resto salió de la caché)
    conflicts: int = 0
    notified: int = 0
    reason: str = ""


def _conflict_notification(user_id: int, leg: Leg, *, now: datetime) -> Notification:
    rec = leg.modes.get(leg.recommended_mode or "")
    travel = f" · {rec.duration_s // 60} min de viaje" if rec else ""
    prev = f"«{leg.origin_title}»" if leg.origin_title else "el compromiso anterior"
    payload: dict[str, Any] = {
        "event_id": leg.event_id,
        "date": leg.event_start.date().isoformat(),
        "event_start": leg.event_start.isoformat(),
        "origin_event_id": leg.origin_event_id,
        "travel_s": leg.travel_s,
    }
    return Notification(
        kind="transport.conflicto",
        severity="alta",
        title=f"No llegás a «{leg.title}»",
        body=(
            f"{prev} termina a las {leg.prev_end:%H:%M} y «{leg.title}» empieza a las "
            f"{leg.event_start:%H:%M}{travel}. Ni en carro alcanza."
            if leg.prev_end
            else f"«{leg.title}» a las {leg.event_start:%H:%M} no se alcanza{travel}."
        ),
        dedup_key=f"transport.conflicto:{user_id}:{leg.event_id}:{leg.event_start.date().isoformat()}",
        created_at=now,
        user_id=user_id,
        payload=payload,
        deep_link="/calendario",
        expires_at=leg.event_start,
    )


async def plan_horizon(
    *,
    user_id: int,
    provider: GeoProvider,
    notifier: Notifier | None,
    cfg: TransportConfig,
    now: datetime,
    days: int | None = None,
    start: date | None = None,
) -> tuple[list[DayPlan], PlanStats]:
    """Planifica `days` días desde hoy (o desde `start`) y avisa los choques. Cada día en su
    propia transacción: un fallo del proveedor a mitad de camino no pierde lo ya calculado."""
    first = start or now.date()
    n = days if days is not None else cfg.horizon_days
    plans: list[DayPlan] = []
    stats = PlanStats()
    for i in range(n):
        day = first + timedelta(days=i)
        with connection() as conn:
            plan = await plan_day(conn, user_id, day, cfg=cfg, provider=provider, now=now)
        plans.append(plan)
        stats.days += 1
        stats.legs += len(plan.legs)
        stats.calls += plan.calls
        stats.conflicts += len(plan.conflicts)
        if notifier is not None:
            for leg in plan.conflicts:
                await notifier.notify(_conflict_notification(user_id, leg, now=now))
                stats.notified += 1
    return plans, stats


async def run_transport_plan(user_id: int) -> PlanStats:
    """Una pasada del plan del día (hoy + el horizonte) para `user_id`: la corrida del scheduler."""
    cfg = TransportConfig.from_env()
    now = datetime.now(cfg.tz)
    provider = build_provider_from_env()
    notifier = build_notifier()
    try:
        _, stats = await plan_horizon(
            user_id=user_id, provider=provider, notifier=notifier, cfg=cfg, now=now
        )
        return stats
    except GeoError as e:  # best-effort: un fallo del proveedor no debe tumbar el daemon
        _log.warning("transport.plan.provider_error", error=str(e))
        return PlanStats(reason="provider_error")
    finally:
        await provider.aclose()


async def run_transport_check(user_id: int) -> TransportStats:
    """Una pasada del daemon de transporte para `user_id` (la corrida que agenda el scheduler)."""
    cfg = TransportConfig.from_env()
    now = datetime.now(cfg.tz)
    provider = build_provider_from_env()
    notifier = build_notifier()
    try:
        return await run_transport_for_user(
            user_id=user_id, provider=provider, notifier=notifier, cfg=cfg, now=now
        )
    except GeoError as e:  # best-effort: un fallo del proveedor no debe tumbar el daemon
        _log.warning("transport.provider_error", error=str(e))
        return TransportStats(reason="provider_error")
    finally:
        await provider.aclose()
