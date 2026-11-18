"""Geo en el API: gateway de pings GPS + lecturas del catálogo para el dashboard.

Gateway, bajo `/gateway/location`:

- POST /pings   — recibe los pings de la app móvil. Mismo surface gateway que el cliente local, pero
                  FUERA del pipeline de inbox: escribe directo en `geo_location_pings` vía el store.
                  Append-only, SIN dedup. Es el contrato que implementará la app.
- GET  /latest  — última ubicación conocida del usuario (read-back / verificación); 404 si no hay.

Lecturas (`places_router`), bajo `/geo`, solo DB (nunca llaman a Maps):

- GET /map      — recorridos por día según el calendario (compromisos con lugar resuelto) + los
                  lugares del rango y las anclas + el trazado por calles de cada tramo
                  (`geo.shapes`, caché por par; la única red de esta lectura). No es GPS.
- GET /coverage — qué compromisos próximos tienen destino resuelto y qué textos faltan.

`user_id` sale de `current_user_id` (la app autentica como cualquier cliente externo). Loggea
`geo.location.received` (lo que llegó) y `geo.location.committed` (lo que se guardó).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from memex.api.auth import current_user_id
from memex.api.schemas import (
    GeoCoverage,
    GeoMap,
    LocationFixRow,
    LocationIngestStats,
    LocationPingBatch,
)
from memex.core.localtime import LOCAL_TZ
from memex.db import connection
from memex.geo.coverage import coverage
from memex.geo.itinerary import itinerary
from memex.geo.shapes import ensure_shapes
from memex.geo.store import PingInput, insert_pings, latest_ping
from memex.logging import get_logger

router = APIRouter(prefix="/gateway/location", tags=["geo"])
places_router = APIRouter(prefix="/geo", tags=["geo"])

UserID = Annotated[int, Depends(current_user_id)]

_log = get_logger("memex.geo.location")

#: Tope del rango de /geo/map: un año de recorridos es más que suficiente para una vista.
_MAX_MAP_DAYS = 400


@places_router.get("/map", response_model=GeoMap)
async def geo_map(
    user_id: UserID,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> dict[str, Any]:
    """Recorridos por día en `[from, to]` (default: 30 días atrás → 30 adelante)."""
    today = datetime.now(LOCAL_TZ).date()
    start = from_ if from_ is not None else today - timedelta(days=30)
    end = to if to is not None else today + timedelta(days=30)
    if end < start:
        raise HTTPException(status_code=422, detail="`to` debe ser igual o posterior a `from`")
    if (end - start).days > _MAX_MAP_DAYS:
        raise HTTPException(status_code=422, detail=f"rango máximo: {_MAX_MAP_DAYS} días")
    with connection() as conn:
        report = itinerary(conn, user_id, start=start, end=end)
        # La forma de cada tramo del recorrido (por calles): caché por par de lugares; solo los
        # pares nuevos salen al enrutador de trazados (sin costo por llamada), acotados por carga.
        report.shapes.update(await ensure_shapes(conn, user_id, report.days))
    return report.to_dict()


@places_router.get("/coverage", response_model=GeoCoverage)
async def geo_coverage(
    user_id: UserID,
    days: Annotated[int, Query(ge=1, le=_MAX_MAP_DAYS)] = 14,
    from_: Annotated[date | None, Query(alias="from")] = None,
) -> dict[str, Any]:
    """Estado del destino de cada compromiso próximo + textos sin resolver."""
    start = from_ if from_ is not None else datetime.now(LOCAL_TZ).date()
    with connection() as conn:
        report = coverage(conn, user_id, start=start, days=days)
    return report.to_dict()


@router.post("/pings", response_model=LocationIngestStats)
async def ingest_pings(body: LocationPingBatch, user_id: UserID) -> dict[str, Any]:
    _log.info("geo.location.received", user_id=user_id, count=len(body.pings))
    pings = [
        PingInput(
            lat=p.lat,
            lng=p.lng,
            captured_at=p.captured_at,
            accuracy_m=p.accuracy_m,
            altitude_m=p.altitude_m,
            heading=p.heading,
            speed_mps=p.speed_mps,
            source=p.source,
            metadata=p.metadata,
        )
        for p in body.pings
    ]
    with connection() as conn:
        inserted = insert_pings(conn, user_id=user_id, pings=pings)
    _log.info("geo.location.committed", user_id=user_id, inserted=inserted)
    return {"inserted": inserted}


@router.get("/latest", response_model=LocationFixRow)
async def latest_location(user_id: UserID) -> dict[str, Any]:
    with connection() as conn:
        fix = latest_ping(conn, user_id=user_id)
    if fix is None:
        raise HTTPException(status_code=404, detail="no location yet")
    return {
        "id": fix.id,
        "lat": fix.point.lat,
        "lng": fix.point.lng,
        "accuracy_m": fix.accuracy_m,
        "altitude_m": fix.altitude_m,
        "heading": fix.heading,
        "speed_mps": fix.speed_mps,
        "captured_at": fix.captured_at,
        "received_at": fix.received_at,
        "source": fix.source,
        "metadata": fix.metadata,
    }
