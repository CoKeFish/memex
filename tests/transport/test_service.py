"""Orquestación del daemon: cruce calendar+geo+notifier con un provider stub (sin red).

Se siembra en bloques `with connection()` PROPIOS (que commitean), no en la fixture `conn` (tx
abierta), porque `find_next_event` y `StoredLocationSource` abren sus propias conexiones.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import ClassVar
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.geo.client import (
    GeocodeResult,
    GeoPoint,
    GeoProvider,
    PlaceResult,
    TravelEstimate,
    TravelMode,
)
from memex.geo.store import PingInput, insert_pings
from memex.notifications import Notification
from memex.transport.config import TransportConfig, TransportSettings
from memex.transport.service import run_transport_for_user

_TZ = ZoneInfo("America/Bogota")
_NOW = datetime(2026, 6, 17, 14, 0, tzinfo=_TZ)
_CFG = TransportConfig.from_env(
    TransportSettings(
        mode="driving",
        buffer_min=10,
        lead_min=30,
        compute_window_min=120,
        horizon_hours=24,
        tz="America/Bogota",
        pickup_min=0,
    )
)
_LAT, _LNG = 4.65, -74.05


class _StubProvider:
    """`GeoProvider` de prueba: travel-time fijo y contador de llamadas (sin red)."""

    name: ClassVar[str] = "stub"

    def __init__(self, *, duration_s: int = 1800) -> None:
        self._duration_s = duration_s
        self.calls = 0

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
        self.calls += 1
        return TravelEstimate(duration_s=self._duration_s, distance_m=5000, mode=mode)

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
    """`Notifier` de prueba: acumula los avisos emitidos."""

    def __init__(self) -> None:
        self.sent: list[Notification] = []

    async def notify(self, notification: Notification) -> None:
        self.sent.append(notification)


def _seed_event(*, start_time: time, lat: float | None = _LAT, lng: float | None = _LNG) -> None:
    with connection() as c:
        c.execute(
            text(
                """
                INSERT INTO mod_calendar_consolidated
                    (user_id, title, starts_on, start_time, location, geo_lat, geo_lng, commitment)
                VALUES (1, 'Reunión', DATE '2026-06-17', :st, 'Aula 301', :lat, :lng, 'confirmado')
                """
            ),
            {"st": start_time, "lat": lat, "lng": lng},
        )


def _seed_ping() -> None:
    with connection() as c:
        insert_pings(
            c,
            user_id=1,
            pings=[PingInput(lat=4.60, lng=-74.08, captured_at=_NOW - timedelta(minutes=2))],
        )


def test_stub_satisfies_protocol() -> None:
    assert isinstance(_StubProvider(), GeoProvider)


@pytest.mark.asyncio
async def test_leave_now_emits_notification() -> None:
    _seed_event(start_time=time(15, 0))  # evento en 60 min
    _seed_ping()
    provider = _StubProvider(duration_s=30 * 60)  # leave_by 14:20 → slack 20 min <= lead 30
    notifier = _CollectingNotifier()
    stats = await run_transport_for_user(
        user_id=1, provider=provider, notifier=notifier, cfg=_CFG, now=_NOW
    )
    assert stats.verdict == "leave_now"
    assert stats.notified == 1
    assert len(notifier.sent) == 1
    sent = notifier.sent[0]
    assert sent.kind == "transport.leave_by"
    assert sent.dedup_key.endswith(":leave_now")
    assert sent.payload["verdict"] == "leave_now"
    assert sent.user_id == 1
    assert sent.deep_link == "/app/agenda"
    # Vencimiento = inicio del evento (15:00 del 2026-06-17, TZ Bogotá).
    assert sent.expires_at == datetime(2026, 6, 17, 15, 0, tzinfo=_TZ)


@pytest.mark.asyncio
async def test_on_time_does_not_emit() -> None:
    _seed_event(start_time=time(15, 0))
    _seed_ping()
    provider = _StubProvider(duration_s=5 * 60)  # leave_by 14:45 → slack 45 min > lead 30
    notifier = _CollectingNotifier()
    stats = await run_transport_for_user(
        user_id=1, provider=provider, notifier=notifier, cfg=_CFG, now=_NOW
    )
    assert stats.verdict == "on_time"
    assert stats.notified == 0
    assert notifier.sent == []


@pytest.mark.asyncio
async def test_no_location_is_unknown_without_emit() -> None:
    _seed_event(start_time=time(15, 0))  # sin ping → no hay ubicación
    provider = _StubProvider(duration_s=30 * 60)
    notifier = _CollectingNotifier()
    stats = await run_transport_for_user(
        user_id=1, provider=provider, notifier=notifier, cfg=_CFG, now=_NOW
    )
    assert stats.verdict == "unknown"
    assert stats.reason == "no_location"
    assert stats.notified == 0


@pytest.mark.asyncio
async def test_no_upcoming_event_is_checked_zero() -> None:
    provider = _StubProvider()  # sin evento sembrado
    notifier = _CollectingNotifier()
    stats = await run_transport_for_user(
        user_id=1, provider=provider, notifier=notifier, cfg=_CFG, now=_NOW
    )
    assert stats.checked == 0
    assert stats.verdict == "none"
    assert stats.notified == 0


@pytest.mark.asyncio
async def test_far_event_skips_maps() -> None:
    _seed_event(start_time=time(17, 30))  # en 3.5 h → más que compute_window (2 h)
    _seed_ping()
    provider = _StubProvider(duration_s=30 * 60)
    notifier = _CollectingNotifier()
    stats = await run_transport_for_user(
        user_id=1, provider=provider, notifier=notifier, cfg=_CFG, now=_NOW
    )
    assert stats.verdict == "on_time"
    assert stats.reason == "too_far"
    assert provider.calls == 0  # no se gastó una llamada a Maps
    assert notifier.sent == []


@pytest.mark.asyncio
async def test_event_without_coords_is_ignored() -> None:
    _seed_event(start_time=time(15, 0), lat=None, lng=None)  # sin geocodificar
    _seed_ping()
    provider = _StubProvider()
    notifier = _CollectingNotifier()
    stats = await run_transport_for_user(
        user_id=1, provider=provider, notifier=notifier, cfg=_CFG, now=_NOW
    )
    assert stats.checked == 0  # se omite: no hay destino que medir
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_announcements_are_not_transport_targets() -> None:
    """Un `anuncio` (convocatoria con lugar y hora) no dispara «¿llego a tiempo?»: no es un lugar
    al que la persona va. Solo lo confirmado/provisional cuenta."""
    with connection() as c:
        c.execute(
            text(
                """
                INSERT INTO mod_calendar_consolidated
                    (user_id, title, starts_on, start_time, location, geo_lat, geo_lng, commitment)
                VALUES (1, 'Hackathon abierto', DATE '2026-06-17', :st, 'Aula 301', :lat, :lng,
                        'anuncio')
                """
            ),
            {"st": time(15, 0), "lat": _LAT, "lng": _LNG},
        )
    _seed_ping()
    from memex.transport.service import find_next_event

    with connection() as c:
        assert find_next_event(c, 1, now=_NOW, cfg=_CFG) is None


_CFG_CARRO = TransportConfig.from_env(
    TransportSettings(
        mode="driving",
        buffer_min=10,
        lead_min=10,
        pickup_min=15,
        compute_window_min=120,
        horizon_hours=24,
        tz="America/Bogota",
    )
)


@pytest.mark.asyncio
async def test_en_carro_cuenta_la_espera_y_avisa_cerca_de_la_hora_de_salir() -> None:
    """30 min de viaje + 15 hasta que llega el carro + 10 de colchón: salir 55 min antes."""
    _seed_event(start_time=time(15, 0))
    _seed_ping()
    notifier = _CollectingNotifier()
    stats = await run_transport_for_user(
        user_id=1,
        provider=_StubProvider(duration_s=30 * 60),
        notifier=notifier,
        cfg=_CFG_CARRO,
        now=datetime(2026, 6, 17, 13, 58, tzinfo=_TZ),
    )
    assert stats.verdict == "leave_now" and stats.notified == 1
    sent = notifier.sent[0]
    assert sent.payload["leave_by"] == datetime(2026, 6, 17, 14, 5, tzinfo=_TZ).isoformat()
    assert "14:05" in sent.body and "~15 para que llegue el carro" in sent.body


@pytest.mark.asyncio
async def test_si_ya_va_en_camino_no_avisa() -> None:
    _seed_event(start_time=time(15, 0))
    now = datetime(2026, 6, 17, 14, 6, tzinfo=_TZ)
    with connection() as c:
        insert_pings(
            c,
            user_id=1,
            pings=[
                PingInput(lat=4.600, lng=-74.080, captured_at=now - timedelta(minutes=10)),
                PingInput(lat=4.610, lng=-74.075, captured_at=now - timedelta(minutes=1)),
            ],
        )
    notifier = _CollectingNotifier()
    stats = await run_transport_for_user(
        user_id=1,
        provider=_StubProvider(duration_s=30 * 60),
        notifier=notifier,
        cfg=_CFG_CARRO,
        now=now,
    )
    assert stats.verdict == "en_camino" and notifier.sent == []


@pytest.mark.asyncio
async def test_si_se_mueve_hacia_otro_lado_si_avisa() -> None:
    """Moverse no basta: alejándose del lugar sigue haciendo falta salir hacia allá."""
    _seed_event(start_time=time(15, 0))
    now = datetime(2026, 6, 17, 14, 6, tzinfo=_TZ)
    with connection() as c:
        insert_pings(
            c,
            user_id=1,
            pings=[
                PingInput(lat=4.600, lng=-74.080, captured_at=now - timedelta(minutes=10)),
                PingInput(lat=4.590, lng=-74.090, captured_at=now - timedelta(minutes=1)),
            ],
        )
    notifier = _CollectingNotifier()
    stats = await run_transport_for_user(
        user_id=1,
        provider=_StubProvider(duration_s=30 * 60),
        notifier=notifier,
        cfg=_CFG_CARRO,
        now=now,
    )
    assert stats.verdict == "late" and stats.notified == 1


@pytest.mark.asyncio
async def test_recalcula_solo_cuando_hace_falta() -> None:
    """Quieto y con tiempo de sobra, el viaje se reusa; pasada media hora, o cerca de la hora de
    salir, se vuelve a pedir."""
    _seed_event(start_time=time(18, 0))
    t0 = datetime(2026, 6, 17, 16, 0, tzinfo=_TZ)  # salir 17:05 → falta más de una hora
    with connection() as c:
        insert_pings(c, user_id=1, pings=[PingInput(lat=4.60, lng=-74.08, captured_at=t0)])
    provider = _StubProvider(duration_s=30 * 60)
    notifier = _CollectingNotifier()

    async def pasada(minuto: int) -> None:
        await run_transport_for_user(
            user_id=1,
            provider=provider,
            notifier=notifier,
            cfg=_CFG_CARRO,
            now=t0 + timedelta(minutes=minuto),
        )

    await pasada(0)
    await pasada(10)
    await pasada(20)
    assert provider.calls == 1  # quieto, reciente, lejos de la hora de salir
    await pasada(30)
    assert provider.calls == 2  # pasó media hora
    await pasada(50)  # 16:50: faltan 15 min para salir → cada pasada recalcula
    await pasada(60)
    assert provider.calls == 4
