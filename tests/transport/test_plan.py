"""Plan del día (`memex.transport.plan`): el calendario dice de dónde salís (casa → A → B), dos
modos por tramo, caché de viajes, reglas sin red (a pie, mismo lugar, ciudad/país, vuelo, sin
origen), choques, lo ya pasado, el aviso `transport.conflicto` y la lectura para el dashboard.

Se siembra en bloques `with connection()` PROPIOS (que commitean): `plan_day` lee y escribe con la
conexión que recibe y `read_plan` se llama aparte, como lo hará el API.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.geo.client import (
    GeocodeResult,
    GeoNotFoundError,
    GeoPoint,
    GeoProvider,
    PlaceResult,
    RouteProvider,
    RouteResult,
    TravelEstimate,
    TravelMode,
)
from memex.notifications import Notification
from memex.transport.config import TransportConfig, TransportSettings
from memex.transport.job import plan_horizon
from memex.transport.plan import (
    KIND_COARSE,
    KIND_FLIGHT,
    KIND_NO_ORIGIN,
    KIND_SAME_PLACE,
    KIND_TRIP,
    KIND_WALK,
    ORIGIN_HOME,
    ORIGIN_NONE,
    ORIGIN_PREVIOUS,
    STATUS_LATE,
    STATUS_NO_DATA,
    STATUS_OK,
    STATUS_PAST,
    STATUS_TIGHT,
    plan_day,
    read_plan,
)

_TZ = ZoneInfo("America/Bogota")
_DAY = date(2026, 6, 17)
_NOW = datetime(2026, 6, 17, 6, 0, tzinfo=_TZ)  # temprano: todo el día por delante
_CFG = TransportConfig.from_env(
    TransportSettings(
        mode="driving",
        buffer_min=10,
        lead_min=30,
        compute_window_min=120,
        horizon_hours=24,
        tz="America/Bogota",
        horizon_days=2,
        airport_buffer_min=150,
        walk_max_m=1200,
        trip_cache_days=7,
        refresh_min=20,
        home_name="casa",
    )
)
# Puntos ficticios: casa, un campus a ~6 km, un café a ~300 m del campus y un sitio lejano.
HOME = (4.6400, -74.0700)
CAMPUS = (4.6950, -74.0400)
CAFE = (4.6970, -74.0410)
FAR = (4.5000, -74.2000)


class _Routes:
    """`GeoProvider` + `RouteProvider` de prueba: duraciones fijas por modo y registro de
    llamadas."""

    name: ClassVar[str] = "stub"

    def __init__(
        self, *, uber_s: int = 20 * 60, transit_s: int = 45 * 60, no_transit: bool = False
    ) -> None:
        self._uber_s = uber_s
        self._transit_s = transit_s
        self._no_transit = no_transit
        self.calls: list[tuple[str, datetime | None, datetime | None]] = []

    async def route(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        *,
        mode: TravelMode = TravelMode.DRIVING,
        departure_time: datetime | None = None,
        arrival_time: datetime | None = None,
    ) -> RouteResult:
        self.calls.append((mode.value, departure_time, arrival_time))
        if mode is TravelMode.TRANSIT:
            if self._no_transit:
                raise GeoNotFoundError("sin transporte público")
            return RouteResult(
                duration_s=self._transit_s,
                distance_m=7000,
                mode=mode,
                polyline="tttt",
                summary="B12 (bus)",
            )
        return RouteResult(
            duration_s=self._uber_s,
            distance_m=6000,
            mode=mode,
            static_duration_s=900,
            polyline="uuuu",
        )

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
        raise AssertionError("con RouteProvider el plan debe usar route()")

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


class _CollectingNotifier:
    def __init__(self) -> None:
        self.sent: list[Notification] = []

    async def notify(self, notification: Notification) -> None:
        self.sent.append(notification)


def _place(
    name: str, latlng: tuple[float, float], *, source: str = "geocode", coarse: bool = False
) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO geo_places "
                    "(user_id, name, formatted_address, lat, lng, coarse, source) "
                    "VALUES (1, :n, :a, :lat, :lng, :c, :s) RETURNING id"
                ),
                {
                    "n": name,
                    "a": f"{name} 123",
                    "lat": latlng[0],
                    "lng": latlng[1],
                    "c": coarse,
                    "s": source,
                },
            ).scalar_one()
        )


def _event(
    title: str,
    start: time | None,
    end: time | None,
    place_id: int | None,
    *,
    commitment: str = "confirmado",
    day: date = _DAY,
) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_consolidated "
                    "(user_id, title, starts_on, start_time, end_time, location, place_id, "
                    " commitment) VALUES (1, :t, :d, :st, :et, 'x', :p, :cm) RETURNING id"
                ),
                {"t": title, "d": day, "st": start, "et": end, "p": place_id, "cm": commitment},
            ).scalar_one()
        )


async def _plan(provider: GeoProvider, *, now: datetime = _NOW, day: date = _DAY) -> Any:
    with connection() as conn:
        return await plan_day(conn, 1, day, cfg=_CFG, provider=provider, now=now)


def _read(day: date = _DAY) -> list[dict[str, Any]]:
    with connection() as conn:
        return read_plan(conn, 1, day)


def _t(hh: int, mm: int = 0) -> datetime:
    return datetime(2026, 6, 17, hh, mm, tzinfo=_TZ)


def test_stub_is_route_provider() -> None:
    assert isinstance(_Routes(), GeoProvider)
    assert isinstance(_Routes(), RouteProvider)


@pytest.mark.asyncio
async def test_chain_home_then_previous_commitment_in_two_modes() -> None:
    home = _place("Casa", HOME, source="ancla")
    campus = _place("Campus", CAMPUS)
    far = _place("Clínica", FAR)
    a = _event("Clase", time(9, 0), time(11, 0), campus)
    b = _event("Cita", time(14, 0), None, far)
    provider = _Routes()

    plan = await _plan(provider)

    assert [lg.event_id for lg in plan.legs] == [a, b]
    first, second = plan.legs
    # Primer tramo del día: desde casa (no hay compromiso anterior contra el que medir).
    assert first.origin is not None and first.origin.id == home
    assert first.origin_kind == ORIGIN_HOME and first.kind == KIND_TRIP
    assert set(first.modes) == {"uber", "transit"}
    assert first.status == STATUS_OK and first.recommended_mode == "transit"  # el más lento
    assert first.leave_at == _t(9, 0) - timedelta(minutes=45) - timedelta(minutes=10)
    assert first.modes["transit"].summary == "B12 (bus)" and first.modes["uber"].polyline == "uuuu"
    # Segundo: desde el compromiso anterior; termina 11:00, en bus llega 11:45 → sobra.
    assert second.origin is not None and second.origin.id == campus
    assert second.origin_kind == ORIGIN_PREVIOUS and second.origin_event_id == a
    assert second.prev_end == _t(11, 0)
    assert second.status == STATUS_OK and second.recommended_mode == "transit"
    assert second.modes["transit"].arrival_at == _t(11, 45) and second.modes["transit"].fits is True
    # Dos tramos x dos modos = 4 llamadas; el bus se pide por «llegar a las» (inicio menos el
    # colchón), el carro por hora de salida.
    assert plan.calls == 4 and len(provider.calls) == 4
    transit_calls = [c for c in provider.calls if c[0] == "transit"]
    assert transit_calls[0][2] == _t(8, 50) and transit_calls[0][1] is None
    uber_calls = [c for c in provider.calls if c[0] == "driving"]
    assert uber_calls[0][1] == _t(8, 20) and uber_calls[0][2] is None


@pytest.mark.asyncio
async def test_second_run_uses_the_trip_cache_and_read_plan_shape() -> None:
    _place("Casa", HOME, source="ancla")
    campus = _place("Campus", CAMPUS)
    _event("Clase", time(9, 0), time(11, 0), campus)
    await _plan(_Routes())

    again = _Routes()
    plan = await _plan(again)
    assert plan.calls == 0 and again.calls == []

    legs = _read()
    assert len(legs) == 1
    lg = legs[0]
    assert lg["title"] == "Clase" and lg["origin_kind"] == ORIGIN_HOME and lg["kind"] == KIND_TRIP
    assert lg["origin"]["name"] == "Casa" and lg["dest"]["name"] == "Campus"
    assert set(lg["modes"]) == {"uber", "transit"}
    assert lg["modes"]["uber"]["duration_s"] == 1200 and lg["modes"]["uber"]["polyline"] == "uuuu"
    assert lg["recommended_mode"] == "transit" and lg["leave_at"] == _t(8, 5).isoformat()
    assert lg["status"] == STATUS_OK and lg["travel_s"] == 2700


@pytest.mark.asyncio
async def test_tight_and_late_against_previous_commitment() -> None:
    _place("Casa", HOME, source="ancla")
    campus = _place("Campus", CAMPUS)
    far = _place("Clínica", FAR)
    _event("Clase", time(9, 0), time(13, 35), campus)
    _event("Cita", time(14, 0), None, far)
    # bus 45 min → 14:20 (no llega); carro 20 min → 13:55 (llega, sin el colchón de 10) → justo
    plan = await _plan(_Routes())
    cita = plan.legs[1]
    assert cita.status == STATUS_TIGHT and cita.recommended_mode == "uber"
    assert cita.modes["transit"].fits is False and cita.modes["uber"].fits is True

    # Ahora la clase termina 13:45: ni en carro (14:05) → no llega, y es un choque de verdad.
    with connection() as c:
        c.execute(
            text("UPDATE mod_calendar_consolidated SET end_time = '13:45' WHERE title = 'Clase'")
        )
    plan = await _plan(_Routes())
    cita = plan.legs[1]
    assert cita.status == STATUS_LATE and cita.recommended_mode == "uber"
    assert [lg.event_id for lg in plan.conflicts] == [cita.event_id]


@pytest.mark.asyncio
async def test_rules_without_network_walk_same_place_coarse_flight_no_origin() -> None:
    campus = _place("Campus", CAMPUS)
    cafe = _place("Café", CAFE)
    lima = _place("Lima", (-12.05, -77.04), coarse=True)
    far = _place("Aeropuerto", FAR)
    a = _event("Clase", time(8, 0), time(9, 0), campus)  # sin casa ni anterior → sin origen
    b = _event("Café con tutor", time(9, 30), time(10, 0), cafe)  # 300 m → a pie
    c = _event("Laboratorio", time(10, 30), time(11, 0), campus)  # a pie de vuelta
    d = _event("Seminario", time(11, 0), None, campus)  # mismo lugar
    e = _event("Viaje", time(12, 0), None, lima)  # ciudad: sin tramo
    f = _event("Vuelo a Lima", time(15, 0), None, far)  # vuelo: aeropuerto N min antes
    g = _event("Cena", time(20, 0), None, campus)  # después de volar no se sabe dónde estás
    provider = _Routes()

    plan = await _plan(provider)

    by_id = {lg.event_id: lg for lg in plan.legs}
    assert by_id[a].kind == KIND_NO_ORIGIN and by_id[a].origin_kind == ORIGIN_NONE
    assert by_id[a].status == STATUS_NO_DATA
    walk = by_id[b]
    assert (
        walk.kind == KIND_WALK and walk.origin_kind == ORIGIN_PREVIOUS and walk.origin_event_id == a
    )
    assert set(walk.modes) == {"a_pie"} and 150 <= walk.modes["a_pie"].duration_s <= 400
    assert walk.status == STATUS_OK and walk.recommended_mode == "a_pie"
    assert by_id[c].kind == KIND_WALK
    assert by_id[d].kind == KIND_SAME_PLACE and by_id[d].status == STATUS_OK
    assert by_id[e].kind == KIND_COARSE and by_id[e].status == STATUS_NO_DATA
    flight = by_id[f]
    assert flight.kind == KIND_FLIGHT and flight.leave_at == _t(12, 30)
    assert flight.origin is not None and flight.origin.id == campus  # el último lugar conocido
    assert by_id[g].kind == KIND_NO_ORIGIN
    assert provider.calls == [] and plan.calls == 0


@pytest.mark.asyncio
async def test_past_commitments_do_not_spend_and_read_as_pasado() -> None:
    _place("Casa", HOME, source="ancla")
    campus = _place("Campus", CAMPUS)
    _event("Clase", time(9, 0), time(11, 0), campus)
    _event("Seminario", time(16, 0), None, campus)
    provider = _Routes()

    plan = await _plan(provider, now=_t(12, 0))

    clase, seminario = plan.legs
    assert clase.status == STATUS_PAST and clase.kind == KIND_TRIP and clase.modes == {}
    assert seminario.kind == KIND_SAME_PLACE  # sigue encadenando desde la clase
    assert plan.calls == 0


@pytest.mark.asyncio
async def test_excludes_anuncios_all_day_and_unresolved_and_cleans_stale_legs() -> None:
    _place("Casa", HOME, source="ancla")
    campus = _place("Campus", CAMPUS)
    kept = _event("Clase", time(9, 0), time(11, 0), campus)
    _event("Charla abierta", time(12, 0), None, campus, commitment="anuncio")
    _event("Feriado", None, None, campus)
    _event("Sin lugar", time(13, 0), None, None)
    gone = _event("Cancelada", time(15, 0), None, campus)
    await _plan(_Routes())
    assert {lg["event_id"] for lg in _read()} == {kept, gone}

    with connection() as c:
        c.execute(
            text(
                "UPDATE mod_calendar_consolidated SET deleted = TRUE, deleted_source = 'user' "
                "WHERE id = :i"
            ),
            {"i": gone},
        )
    await _plan(_Routes())
    assert [lg["event_id"] for lg in _read()] == [kept]  # la última corrida gana


@pytest.mark.asyncio
async def test_transit_unavailable_falls_back_to_uber_only() -> None:
    _place("Casa", HOME, source="ancla")
    far = _place("Clínica", FAR)
    _event("Cita", time(14, 0), None, far)
    plan = await _plan(_Routes(no_transit=True))
    leg = plan.legs[0]
    assert set(leg.modes) == {"uber"} and leg.recommended_mode == "uber" and leg.status == STATUS_OK
    assert plan.calls == 1  # el bus sin ruta no se guarda como viaje


@pytest.mark.asyncio
async def test_plan_horizon_notifies_real_conflicts_once_per_commitment() -> None:
    _place("Casa", HOME, source="ancla")
    campus = _place("Campus", CAMPUS)
    far = _place("Clínica", FAR)
    _event("Clase", time(9, 0), time(13, 45), campus)
    cita = _event("Cita", time(14, 0), None, far)
    _event("Mañana", time(9, 0), None, far, day=_DAY + timedelta(days=1))
    notifier = _CollectingNotifier()

    plans, stats = await plan_horizon(
        user_id=1, provider=_Routes(), notifier=notifier, cfg=_CFG, now=_NOW
    )

    assert stats.days == 2 and stats.legs == 3 and stats.conflicts == 1 and stats.notified == 1
    assert [p.date for p in plans] == [_DAY, _DAY + timedelta(days=1)]
    sent = notifier.sent[0]
    assert sent.kind == "transport.conflicto" and sent.user_id == 1
    assert sent.dedup_key == f"transport.conflicto:1:{cita}:2026-06-17"
    assert "Cita" in sent.title and "13:45" in sent.body and "14:00" in sent.body
    assert sent.expires_at == _t(14, 0) and sent.deep_link == "/calendario"


@pytest.mark.asyncio
async def test_transport_plan_endpoint_reads_the_table(client: Any) -> None:
    _place("Casa", HOME, source="ancla")
    campus = _place("Campus", CAMPUS)
    _event("Clase", time(9, 0), time(11, 0), campus)
    await _plan(_Routes())

    body = client.get("/transport/plan?date=2026-06-17").json()
    assert body["date"] == "2026-06-17" and body["horizon_days"] >= 1
    assert len(body["legs"]) == 1
    leg = body["legs"][0]
    assert leg["title"] == "Clase" and leg["origin_kind"] == ORIGIN_HOME
    assert leg["dest"]["name"] == "Campus" and leg["modes"]["transit"]["summary"] == "B12 (bus)"
    assert leg["recommended_mode"] == "transit" and leg["status"] == STATUS_OK
    assert client.get("/transport/plan?date=2026-06-18").json()["legs"] == []
