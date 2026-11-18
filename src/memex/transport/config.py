"""Config del daemon de transporte (env-driven) → valores resueltos.

`TransportSettings` lee el entorno (prefijo `MEMEX_TRANSPORT_`) en minutos/horas/strings;
`TransportConfig.from_env` los resuelve a `timedelta`/`TravelMode`/`ZoneInfo` para que el resto del
subsistema reciba tipos ya cocinados. Prefijo de env propio (no choca con `memex.config.Settings`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict

from memex.geo.client import TravelMode


class TransportSettings(BaseSettings):
    """Perillas crudas del daemon de transporte (env `MEMEX_TRANSPORT_*`)."""

    model_config = SettingsConfigDict(
        env_prefix="MEMEX_TRANSPORT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mode: str = "driving"  # modo de viaje por default (un valor de TravelMode)
    buffer_min: int = 10  # colchón de llegada: querés estar N min antes del inicio
    # ventana de aviso: avisar cuando falten <= N min para salir. Más ancha que el intervalo del
    # job (cada 10 min) para que siempre caiga una corrida dentro y no se salte a «vas tarde».
    lead_min: int = 15
    # En carro, el tiempo hasta que llega el Uber/taxi (aceptarlo, que llegue): se suma al
    # viaje. 30 min de viaje + 15 de espera + 10 de colchón = salir 55 min antes.
    pickup_min: int = 15
    # «Ya vas en camino»: si en los últimos N min te moviste más de M metros (o vas a más de
    # ~9 km/h), no se avisa de salir: ya saliste.
    moving_window_min: int = 15
    moving_min_m: int = 300
    compute_window_min: int = 120  # NO se llama a Maps si el evento está más lejos que esto
    horizon_hours: int = 24  # hasta dónde adelante se busca el próximo evento
    tz: str = "America/Bogota"  # huso para interpretar la hora local de los eventos
    # --- plan del día (S2, docs/desplazamientos.md §3) ---
    horizon_days: int = 2  # cuántos días planifica (hoy y mañana)
    airport_buffer_min: int = 150  # vuelo: «estar en el aeropuerto N min antes», sin ruta
    walk_max_m: int = 1200  # a menos de esto en línea recta se va a pie (sin llamar a Maps)
    trip_cache_days: int = 7  # un viaje cacheado (mismo par, misma franja) vale estos días
    refresh_min: int = 20  # para HOY, dentro de la ventana de cálculo, se refresca cada N min
    home_name: str = "casa"  # nombre del ancla que es el origen del primer tramo del día


@dataclass(frozen=True)
class TransportConfig:
    """Config resuelta del daemon (tipos ya cocinados)."""

    mode: TravelMode
    buffer: timedelta
    lead_window: timedelta
    compute_window: timedelta
    horizon: timedelta
    tz: ZoneInfo
    horizon_days: int = 2
    airport_buffer: timedelta = timedelta(minutes=150)
    walk_max_m: int = 1200
    trip_cache: timedelta = timedelta(days=7)
    refresh: timedelta = timedelta(minutes=20)
    home_name: str = "casa"
    pickup: timedelta = timedelta(minutes=15)
    moving_window: timedelta = timedelta(minutes=15)
    moving_min_m: int = 300

    @classmethod
    def from_env(cls, settings: TransportSettings | None = None) -> TransportConfig:
        """Resuelve los settings crudos (o los del entorno si no se pasan) a tipos del dominio."""
        s = settings if settings is not None else TransportSettings()
        return cls(
            mode=TravelMode(s.mode),
            buffer=timedelta(minutes=s.buffer_min),
            lead_window=timedelta(minutes=s.lead_min),
            compute_window=timedelta(minutes=s.compute_window_min),
            horizon=timedelta(hours=s.horizon_hours),
            tz=ZoneInfo(s.tz),
            horizon_days=max(1, s.horizon_days),
            airport_buffer=timedelta(minutes=s.airport_buffer_min),
            walk_max_m=s.walk_max_m,
            trip_cache=timedelta(days=s.trip_cache_days),
            refresh=timedelta(minutes=s.refresh_min),
            home_name=s.home_name,
            pickup=timedelta(minutes=max(0, s.pickup_min)),
            moving_window=timedelta(minutes=max(1, s.moving_window_min)),
            moving_min_m=max(50, s.moving_min_m),
        )
