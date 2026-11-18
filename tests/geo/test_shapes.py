"""Trazados de los recorridos (`geo.shapes`): pares consecutivos, reglas sin red (ciudad/país,
vuelo), caché por par, tope por carga y el enrutador inyectado (sin red)."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, ClassVar

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.geo.client import (
    GeocodeResult,
    GeoConfigError,
    GeoNotFoundError,
    GeoPoint,
    GeoProviderError,
    PlaceResult,
    RouteResult,
    TravelEstimate,
    TravelMode,
)
from memex.geo.itinerary import ItineraryDay, Stop
from memex.geo.shapes import (
    MAX_NEW_PER_REQUEST,
    SHAPE_PENDIENTE,
    SHAPE_RECTA,
    SHAPE_RUTA,
    SHAPE_VUELO,
    classify,
    ensure_shapes,
    pairs_of,
    shape_key,
)


class _Router:
    """`RouteProvider` de prueba: trazado fijo, sin red; registra las llamadas."""

    name: ClassVar[str] = "stub"

    def __init__(self, *, fail: bool = False, missing: set[str] | None = None) -> None:
        self.calls: list[tuple[GeoPoint, GeoPoint]] = []
        self._fail = fail
        self._missing = missing or set()

    async def route(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        *,
        mode: TravelMode = TravelMode.DRIVING,
        departure_time: datetime | None = None,
        arrival_time: datetime | None = None,
    ) -> RouteResult:
        self.calls.append((origin, destination))
        if self._fail:
            raise GeoProviderError(503, "caído")
        if f"{origin.lat},{origin.lng}" in self._missing:
            raise GeoNotFoundError("sin ruta")
        return RouteResult(duration_s=600, distance_m=3000, polyline=f"poly{len(self.calls)}")

    async def geocode(self, address: str) -> GeocodeResult:
        return GeocodeResult(point=GeoPoint(0.0, 0.0), formatted_address=address)

    async def travel_estimate(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        *,
        mode: TravelMode = TravelMode.DRIVING,
        departure_time: datetime | None = None,
    ) -> TravelEstimate:
        return TravelEstimate(duration_s=600, distance_m=3000, mode=mode)

    async def reverse_geocode(self, point: GeoPoint) -> GeocodeResult:
        return GeocodeResult(point=point, formatted_address="stub")

    async def nearby_place(
        self,
        point: GeoPoint,
        *,
        radius_m: float = 50.0,
        included_types: tuple[str, ...] | None = None,
    ) -> PlaceResult:
        return PlaceResult(name="Stub", formatted_address="stub", point=point)

    async def aclose(self) -> None:
        return None


def _place(name: str, lat: float, lng: float, *, coarse: bool = False) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO geo_places (user_id, name, formatted_address, lat, lng, coarse, "
                    "source) VALUES (1, :n, :a, :lat, :lng, :c, 'geocode') RETURNING id"
                ),
                {"n": name, "a": name, "lat": lat, "lng": lng, "c": coarse},
            ).scalar_one()
        )


def _stop(
    place_id: int, lat: float, lng: float, *, coarse: bool = False, event_id: int = 1
) -> Stop:
    return Stop(
        event_id=event_id,
        title="x",
        start_time=time(9, 0),
        end_time=None,
        location="x",
        commitment="confirmado",
        place_id=place_id,
        place_name=f"p{place_id}",
        place_address="",
        lat=lat,
        lng=lng,
        coarse=coarse,
    )


def _day(*stops: Stop, d: date = date(2026, 10, 14)) -> ItineraryDay:
    return ItineraryDay(date=d, stops=list(stops))


async def _run(
    days: list[ItineraryDay], provider: Any, env: dict[str, str] | None = None
) -> dict[str, Any]:
    def factory(**kw: Any) -> Any:
        if provider is None:
            raise GeoConfigError("sin key")
        return provider

    with connection() as c:
        return await ensure_shapes(c, 1, days, build_provider=factory, env=env or {})


def test_pairs_and_classify_rules() -> None:
    home = _stop(1, 4.64, -74.07)
    campus = _stop(2, 4.69, -74.04)
    lima = _stop(3, -12.05, -77.04, coarse=True)
    madrid = _stop(4, 40.4, -3.7)
    pairs = pairs_of([_day(home, campus, campus, home, lima, madrid), _day(home, campus)])
    assert [p.key for p in pairs] == ["1-2", "2-1", "1-3", "3-4"]  # sin repetidos ni «mismo lugar»
    by_key = {p.key: p for p in pairs}
    assert classify(by_key["1-2"]) is None  # local: se rutea
    assert classify(by_key["1-3"]) == SHAPE_RECTA  # toca una ciudad
    assert classify(by_key["3-4"]) == SHAPE_RECTA  # ídem (la ciudad gana sobre la distancia)
    assert classify(pairs_of([_day(home, madrid)])[0]) == SHAPE_VUELO  # ≥ 150 km


@pytest.mark.asyncio
async def test_routes_once_per_pair_then_cache() -> None:
    home = _place("Casa", 4.64, -74.07)
    campus = _place("Campus", 4.69, -74.04)
    days = [
        _day(_stop(home, 4.64, -74.07), _stop(campus, 4.69, -74.04)),
        _day(_stop(home, 4.64, -74.07), _stop(campus, 4.69, -74.04), d=date(2026, 10, 15)),
    ]
    router = _Router()

    shapes = await _run(days, router)
    assert shapes == {shape_key(home, campus): {"kind": SHAPE_RUTA, "polyline": "poly1"}}
    assert len(router.calls) == 1  # dos días, el mismo par: una llamada
    assert router.calls[0] == (GeoPoint(4.64, -74.07), GeoPoint(4.69, -74.04))

    again = _Router()
    assert await _run(days, again) == shapes
    assert again.calls == []  # caché


@pytest.mark.asyncio
async def test_no_route_is_cached_as_recta_and_failures_stay_pending() -> None:
    a = _place("A", 4.64, -74.07)
    b = _place("B", 4.69, -74.04)
    days = [_day(_stop(a, 4.64, -74.07), _stop(b, 4.69, -74.04))]
    shapes = await _run(days, _Router(missing={"4.64,-74.07"}))
    assert shapes[shape_key(a, b)] == {"kind": SHAPE_RECTA, "polyline": None}
    again = _Router()
    await _run(days, again)
    assert again.calls == []  # «sin ruta» también se recuerda

    c = _place("C", 4.60, -74.10)
    days2 = [_day(_stop(b, 4.69, -74.04), _stop(c, 4.60, -74.10))]
    assert (await _run(days2, _Router(fail=True)))[shape_key(b, c)]["kind"] == SHAPE_PENDIENTE
    retry = _Router()
    assert (await _run(days2, retry))[shape_key(b, c)]["kind"] == SHAPE_RUTA  # se reintenta
    assert len(retry.calls) == 1


@pytest.mark.asyncio
async def test_without_key_or_off_everything_is_pending_without_network() -> None:
    a = _place("A", 4.64, -74.07)
    b = _place("B", 4.69, -74.04)
    days = [_day(_stop(a, 4.64, -74.07), _stop(b, 4.69, -74.04))]
    assert (await _run(days, None))[shape_key(a, b)]["kind"] == SHAPE_PENDIENTE
    router = _Router()
    out = await _run(days, router, env={"MEMEX_GEO_SHAPES_PROVIDER": "off"})
    assert out[shape_key(a, b)]["kind"] == SHAPE_PENDIENTE and router.calls == []


@pytest.mark.asyncio
async def test_caps_new_requests_per_load() -> None:
    ids = [_place(f"P{i}", 4.6 + i * 0.001, -74.07) for i in range(MAX_NEW_PER_REQUEST + 3)]
    stops = [_stop(pid, 4.6 + i * 0.001, -74.07, event_id=i) for i, pid in enumerate(ids)]
    router = _Router()
    out = await _run([_day(*stops)], router)
    assert len(router.calls) == MAX_NEW_PER_REQUEST
    assert sum(1 for v in out.values() if v["kind"] == SHAPE_PENDIENTE) == 2
    assert sum(1 for v in out.values() if v["kind"] == SHAPE_RUTA) == MAX_NEW_PER_REQUEST


def test_geo_map_endpoint_carries_shapes(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEMEX_GEO_SHAPES_PROVIDER", "off")
    home = _place("Casa", 4.64, -74.07)
    campus = _place("Campus", 4.69, -74.04)
    with connection() as c:
        for i, pid in enumerate((home, campus)):
            c.execute(
                text(
                    "INSERT INTO mod_calendar_consolidated (user_id, title, starts_on, start_time, "
                    "location, place_id, commitment) "
                    "VALUES (1, :t, DATE '2026-10-14', :st, 'x', :p, 'confirmado')"
                ),
                {"t": f"E{i}", "st": time(9 + i, 0), "p": pid},
            )
    body = client.get("/geo/map?from=2026-10-14&to=2026-10-14").json()
    assert body["shapes"] == {shape_key(home, campus): {"kind": SHAPE_PENDIENTE, "polyline": None}}
