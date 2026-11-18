"""Transporte en el API: «¿llego a mi próximo evento?» y el plan del día.

- GET  /transport/next-arrival   — veredicto a pedido (calcula al vuelo; puede gastar Maps).
- GET  /transport/plan?date=     — los tramos del día, LEÍDOS de `transport_legs` (nunca Maps).
- GET  /transport/ruta?lat=&lng=&llegar= — cómo llegar desde donde estás (carro y bus).
- POST /transport/plan/recompute — recalcula el plan de `date` (+ `days`) con el proveedor; es
                                   la acción explícita «recalcular rutas» del dashboard. No
                                   emite avisos (eso lo hace el job `transport_plan`).

Un fallo del proveedor se traduce a 502.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from memex.api.auth import current_user_id
from memex.api.schemas import TransportPlanOut, TransportRecomputeOut
from memex.db import connection
from memex.geo.client import GeoError, GeoPoint, TravelMode
from memex.geo.providers import build_provider_from_env
from memex.geo.service import estimate_trip
from memex.geo.store import latest_ping
from memex.transport.config import TransportConfig
from memex.transport.job import plan_horizon
from memex.transport.plan import home_anchor, read_plan
from memex.transport.service import assess_next_arrival

router = APIRouter(prefix="/transport", tags=["transport"])

UserID = Annotated[int, Depends(current_user_id)]
#: Tope de días por recálculo: cada día son hasta ~2 llamadas por tramo.
_MAX_RECOMPUTE_DAYS = 7


class NextArrivalResponse(BaseModel):
    """Veredicto de llegada al próximo evento (o `upcoming=False` si no hay ninguno medible)."""

    upcoming: bool
    event_id: int | None = None
    title: str | None = None
    event_start: datetime | None = None
    verdict: str | None = None
    leave_by: datetime | None = None
    travel_seconds: int | None = None
    reason: str | None = None


@router.get("/next-arrival", response_model=NextArrivalResponse)
async def next_arrival(user_id: UserID) -> NextArrivalResponse:
    """¿Llego a tiempo a mi próximo evento? Calcula al vuelo (puede gastar una llamada a Maps)."""
    cfg = TransportConfig.from_env()
    now = datetime.now(cfg.tz)
    try:
        provider = build_provider_from_env()
        try:
            result = await assess_next_arrival(user_id=user_id, provider=provider, cfg=cfg, now=now)
        finally:
            await provider.aclose()
    except GeoError as e:
        raise HTTPException(status_code=502, detail=f"proveedor de mapas: {e}") from e
    if result is None:
        return NextArrivalResponse(upcoming=False)
    assessment = result.assessment
    return NextArrivalResponse(
        upcoming=True,
        event_id=result.event_id,
        title=result.title,
        event_start=result.event_start,
        verdict=assessment.verdict.value,
        leave_by=assessment.leave_by,
        travel_seconds=assessment.travel_seconds,
        reason=result.reason,
    )


class RutaModo(BaseModel):
    modo: str  # carro | bus
    viaje_min: int
    #: En carro, lo que tarda en llegar el Uber/taxi (se suma antes de salir).
    espera_min: int = 0
    distancia_km: float
    #: A qué hora salir para llegar (`llegar` menos viaje, espera y colchón); None sin `llegar`.
    salir_a: datetime | None = None


class RutaOut(BaseModel):
    """Cómo llegar a un lugar desde donde estás: carro (con la espera del carro) y bus, con la
    hora de salir y los enlaces para ver la ruta en Google Maps."""

    origen: str
    #: Hace cuánto llegó la ubicación del celular (None si el origen es «casa»).
    origen_hace_min: int | None = None
    modos: list[RutaModo]
    maps_carro: str
    maps_bus: str


#: Una ruta calculada vale este tiempo (mismo origen redondeado, mismo destino): abrir y cerrar el
#: desplegable no gasta llamadas a Maps.
_RUTA_TTL_S = 600
_RUTA_CACHE: dict[tuple[Any, ...], tuple[float, Any]] = {}
#: Más vieja que esto, la ubicación del celular ya no dice dónde estás: se usa «casa».
_UBICACION_FRESCA_MIN = 60


def _maps(dest: GeoPoint, modo: str, origen: GeoPoint | None) -> str:
    q = {"api": "1", "destination": f"{dest.lat},{dest.lng}", "travelmode": modo}
    if origen is not None:
        q["origin"] = f"{origen.lat},{origen.lng}"
    return "https://www.google.com/maps/dir/?" + urlencode(q)


@router.get("/ruta", response_model=RutaOut)
async def ruta(
    user_id: UserID,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lng: Annotated[float, Query(ge=-180, le=180)],
    llegar: datetime | None = None,
) -> RutaOut:
    """Cómo llegar a (lat, lng) desde la ubicación actual del celular (si es reciente) o desde
    «casa»: viaje en carro (con tráfico y la espera del carro) y en bus, y a qué hora salir para
    llegar a `llegar`. Calcula al vuelo (hasta 2 llamadas a Maps, en caché 10 min)."""
    cfg = TransportConfig.from_env()
    now = datetime.now(cfg.tz)
    dest = GeoPoint(lat, lng)
    with connection() as conn:
        fix = latest_ping(conn, user_id=user_id)
        home = None
        if fix is None or now - fix.captured_at > timedelta(minutes=_UBICACION_FRESCA_MIN):
            home = home_anchor(conn, user_id, cfg.home_name)
    if (
        home is None
        and fix is not None
        and now - fix.captured_at <= timedelta(minutes=_UBICACION_FRESCA_MIN)
    ):
        origen = fix.point
        origen_txt = "tu ubicación"
        hace: int | None = int((now - fix.captured_at).total_seconds() // 60)
    elif home is not None:
        origen = GeoPoint(home.lat, home.lng)
        origen_txt = "casa"
        hace = None
    else:
        raise HTTPException(
            status_code=422, detail="No hay ubicación reciente del celular ni «casa» declarada."
        )
    if llegar is not None and llegar.tzinfo is None:
        llegar = llegar.replace(tzinfo=cfg.tz)
    # El tráfico de la hora en que se va a salir, no el de ahora (pedir de noche la ruta de mañana
    # a las 7 daba 18 min sin trancón). Una hora antes de llegar es buena aproximación.
    salida_est = max(now, llegar - timedelta(hours=1)) if llegar is not None else now
    modos: list[RutaModo] = []
    try:
        provider = build_provider_from_env()
        try:
            for modo, travel_mode in (("carro", TravelMode.DRIVING), ("bus", TravelMode.TRANSIT)):
                key = (
                    round(origen.lat, 3),
                    round(origen.lng, 3),
                    round(lat, 4),
                    round(lng, 4),
                    modo,
                    int(salida_est.timestamp() // 900),
                )
                hit = _RUTA_CACHE.get(key)
                if hit is not None and time.monotonic() - hit[0] < _RUTA_TTL_S:
                    est = hit[1]
                else:
                    try:
                        est = await estimate_trip(
                            provider,
                            origin=origen,
                            destination=dest,
                            mode=travel_mode,
                            departure_time=salida_est,
                        )
                    except GeoError:
                        continue  # sin bus (o sin ruta) se muestra lo que haya
                    _RUTA_CACHE[key] = (time.monotonic(), est)
                viaje_s = est.duration_in_traffic_s or est.duration_s
                espera = cfg.pickup if modo == "carro" else timedelta(0)
                salir = (
                    llegar - timedelta(seconds=viaje_s) - espera - cfg.buffer if llegar else None
                )
                modos.append(
                    RutaModo(
                        modo=modo,
                        viaje_min=round(viaje_s / 60),
                        espera_min=round(espera.total_seconds() / 60),
                        distancia_km=round(est.distance_m / 1000, 1),
                        salir_a=salir,
                    )
                )
        finally:
            await provider.aclose()
    except GeoError as e:
        raise HTTPException(status_code=502, detail=f"proveedor de mapas: {e}") from e
    o = None if origen_txt == "tu ubicación" else origen  # Maps usa la ubicación del celular
    return RutaOut(
        origen=origen_txt,
        origen_hace_min=hace,
        modos=modos,
        maps_carro=_maps(dest, "driving", o),
        maps_bus=_maps(dest, "transit", o),
    )


@router.get("/plan", response_model=TransportPlanOut)
async def transport_plan(
    user_id: UserID, date_: Annotated[date | None, Query(alias="date")] = None
) -> dict[str, Any]:
    """Los tramos del día (default hoy), tal como los dejó la última corrida del plan. Solo DB."""
    cfg = TransportConfig.from_env()
    day = date_ or datetime.now(cfg.tz).date()
    with connection() as conn:
        legs = read_plan(conn, user_id, day)
    return {"date": day.isoformat(), "horizon_days": cfg.horizon_days, "legs": legs}


@router.post("/plan/recompute", response_model=TransportRecomputeOut)
async def transport_plan_recompute(
    user_id: UserID,
    date_: Annotated[date | None, Query(alias="date")] = None,
    days: Annotated[int, Query(ge=1, le=_MAX_RECOMPUTE_DAYS)] = 1,
) -> dict[str, Any]:
    """Recalcula el plan desde `date` (default hoy) por `days` días. Llama al proveedor solo para
    los viajes cuya caché venció; devuelve cuántas llamadas costó."""
    cfg = TransportConfig.from_env()
    now = datetime.now(cfg.tz)
    start = date_ or now.date()
    try:
        provider = build_provider_from_env()
        try:
            plans, stats = await plan_horizon(
                user_id=user_id,
                provider=provider,
                notifier=None,
                cfg=cfg,
                now=now,
                days=days,
                start=start,
            )
        finally:
            await provider.aclose()
    except GeoError as e:
        raise HTTPException(status_code=502, detail=f"proveedor de mapas: {e}") from e
    return {
        "days": [
            {
                "date": p.date.isoformat(),
                "legs": len(p.legs),
                "calls": p.calls,
                "conflicts": len(p.conflicts),
            }
            for p in plans
        ],
        "calls": stats.calls,
    }
