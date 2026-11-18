"""Trazados de los recorridos del mapa: un recorrido local se pinta por calles, no en línea recta.

Para cada par de paradas consecutivas de un día (origen → destino, lugares distintos) /mapa
necesita la forma del camino. Reglas:

- Par que toca una ciudad/país (`coarse`) → `recta` (no hay un sitio al que rutear).
- Par lejano (≥ `FLIGHT_MIN_M`, 150 km: vuelos, otra ciudad) → `vuelo`: una recta a propósito.
- Lo demás → `ruta`: se pide UNA vez por par al enrutador de trazados (perilla
  `MEMEX_GEO_SHAPES_PROVIDER`: `ors` por default — OpenRouteService no cobra por llamada —, `google`
  para usar el mismo proveedor del plan, `off` para no pedir nada) y se cachea en
  `geo_route_shapes` para siempre. Sin ruta (el enrutador no la encuentra) se guarda `polyline`
  NULL y se dibuja `recta` sin volver a pedir. Sin llave o con el enrutador caído el par queda
  `pendiente` (se dibuja recta y se reintenta en la próxima carga).

Es la ÚNICA red que hace `GET /geo/map`, acotada por `MAX_NEW_PER_REQUEST` por carga: la primera
vista de un rango llena la caché; las siguientes no tocan la red. El plan del día (Google, con
tráfico) pinta sus propias rutas encima; esto es la forma del recorrido, no el tiempo de viaje.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.geo.client import (
    GeoConfigError,
    GeoNotFoundError,
    GeoPoint,
    GeoProvider,
    GeoProviderError,
    RouteProvider,
    RouteResult,
    haversine_m,
)
from memex.geo.itinerary import ItineraryDay, Stop
from memex.geo.providers import build_provider_from_env
from memex.logging import get_logger

_log = get_logger("memex.geo.shapes")

SHAPE_RUTA = "ruta"
SHAPE_VUELO = "vuelo"
SHAPE_RECTA = "recta"
SHAPE_PENDIENTE = "pendiente"

FLIGHT_MIN_M = 150_000
MAX_NEW_PER_REQUEST = 30
CONCURRENCY = 4
SHAPES_PROVIDER_ENV = "MEMEX_GEO_SHAPES_PROVIDER"
DEFAULT_SHAPES_PROVIDER = "ors"

#: Firma de `build_provider_from_env` que recibe `provider=`; inyectable en tests.
ProviderFactory = Callable[..., GeoProvider]


@dataclass(frozen=True)
class Pair:
    origin: Stop
    dest: Stop

    @property
    def key(self) -> str:
        return shape_key(self.origin.place_id, self.dest.place_id)


def shape_key(origin_id: int, dest_id: int) -> str:
    return f"{origin_id}-{dest_id}"


def pairs_of(days: Iterable[ItineraryDay]) -> list[Pair]:
    """Los pares (origen → destino) distintos de paradas consecutivas, en orden de aparición."""
    seen: set[str] = set()
    out: list[Pair] = []
    for day in days:
        prev: Stop | None = None
        for stop in day.stops:
            if prev is not None and prev.place_id != stop.place_id:
                pair = Pair(prev, stop)
                if pair.key not in seen:
                    seen.add(pair.key)
                    out.append(pair)
            prev = stop
    return out


def classify(pair: Pair) -> str | None:
    """`recta`/`vuelo` cuando no hay nada que rutear; None cuando hace falta el enrutador."""
    if pair.origin.coarse or pair.dest.coarse:
        return SHAPE_RECTA
    a = GeoPoint(pair.origin.lat, pair.origin.lng)
    b = GeoPoint(pair.dest.lat, pair.dest.lng)
    if haversine_m(a, b) >= FLIGHT_MIN_M:
        return SHAPE_VUELO
    return None


def load_shapes(conn: Connection, user_id: int, pairs: Iterable[Pair]) -> dict[str, str | None]:
    """`clave → polyline` (None = el enrutador no encontró ruta) de los pares ya cacheados."""
    wanted = list(pairs)
    if not wanted:
        return {}
    rows = conn.execute(
        text(
            """
            SELECT origin_place_id, dest_place_id, polyline FROM geo_route_shapes
            WHERE user_id = :uid AND origin_place_id = ANY(:o) AND dest_place_id = ANY(:d)
            """
        ),
        {
            "uid": user_id,
            "o": sorted({p.origin.place_id for p in wanted}),
            "d": sorted({p.dest.place_id for p in wanted}),
        },
    ).all()
    keys = {p.key for p in wanted}
    return {
        shape_key(int(o), int(d)): (str(poly) if poly is not None else None)
        for o, d, poly in rows
        if shape_key(int(o), int(d)) in keys
    }


def store_shape(
    conn: Connection, user_id: int, pair: Pair, result: RouteResult | None, *, provider: str
) -> None:
    conn.execute(
        text(
            """
            INSERT INTO geo_route_shapes
              (user_id, origin_place_id, dest_place_id, provider, polyline, distance_m, duration_s)
            VALUES (:uid, :o, :d, :prov, :poly, :dist, :dur)
            ON CONFLICT (user_id, origin_place_id, dest_place_id) DO UPDATE SET
              provider = EXCLUDED.provider, polyline = EXCLUDED.polyline,
              distance_m = EXCLUDED.distance_m, duration_s = EXCLUDED.duration_s,
              created_at = NOW()
            """
        ),
        {
            "uid": user_id,
            "o": pair.origin.place_id,
            "d": pair.dest.place_id,
            "prov": provider,
            "poly": result.polyline if result is not None else None,
            "dist": result.distance_m if result is not None else None,
            "dur": result.duration_s if result is not None else None,
        },
    )


def _entry(kind: str, polyline: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "polyline": polyline}


async def _fetch_many(
    provider: RouteProvider, pairs: list[Pair]
) -> list[tuple[Pair, RouteResult | None | Exception]]:
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(pair: Pair) -> tuple[Pair, RouteResult | None | Exception]:
        async with sem:
            a = GeoPoint(pair.origin.lat, pair.origin.lng)
            b = GeoPoint(pair.dest.lat, pair.dest.lng)
            try:
                return pair, await provider.route(a, b)
            except GeoNotFoundError:
                return pair, None
            except GeoProviderError as e:  # caído / cuota: queda pendiente, se reintenta luego
                return pair, e

    return list(await asyncio.gather(*(one(p) for p in pairs)))


async def ensure_shapes(
    conn: Connection,
    user_id: int,
    days: Iterable[ItineraryDay],
    *,
    build_provider: ProviderFactory = build_provider_from_env,
    env: Mapping[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """`clave → {kind, polyline}` para cada par del recorrido; pide al enrutador solo lo que no
    está en caché (hasta `MAX_NEW_PER_REQUEST`) y lo guarda."""
    environ = env if env is not None else os.environ
    pairs = pairs_of(days)
    out: dict[str, dict[str, Any]] = {}
    cached = load_shapes(conn, user_id, pairs)
    missing: list[Pair] = []
    for pair in pairs:
        kind = classify(pair)
        if kind is not None:
            out[pair.key] = _entry(kind)
        elif pair.key in cached:
            poly = cached[pair.key]
            out[pair.key] = _entry(SHAPE_RUTA if poly else SHAPE_RECTA, poly)
        else:
            missing.append(pair)
    if not missing:
        return out

    provider_name = environ.get(SHAPES_PROVIDER_ENV, DEFAULT_SHAPES_PROVIDER).strip().lower()
    provider: GeoProvider | None = None
    if provider_name and provider_name != "off":
        try:
            provider = build_provider(provider=provider_name)
        except GeoConfigError as e:
            _log.info("geo.shapes.skip_no_key", provider=provider_name, error=str(e))
    fetched = 0
    if provider is not None and isinstance(provider, RouteProvider):
        batch = missing[:MAX_NEW_PER_REQUEST]
        try:
            results = await _fetch_many(provider, batch)
        finally:
            await provider.aclose()
        for pair, result in results:
            if isinstance(result, Exception):
                _log.warning("geo.shapes.failed", pair=pair.key, error=str(result))
                continue
            store_shape(conn, user_id, pair, result, provider=provider_name)
            out[pair.key] = _entry(SHAPE_RUTA if result and result.polyline else SHAPE_RECTA,
                                   result.polyline if result else None)  # fmt: skip
            fetched += 1
    elif provider is not None:
        _log.info("geo.shapes.provider_without_routes", provider=provider_name)
        await provider.aclose()
    for pair in missing:
        out.setdefault(pair.key, _entry(SHAPE_PENDIENTE))
    _log.info(
        "geo.shapes.done",
        user_id=user_id,
        pairs=len(pairs),
        cached=len(cached),
        fetched=fetched,
        pending=sum(1 for v in out.values() if v["kind"] == SHAPE_PENDIENTE),
    )
    return out
