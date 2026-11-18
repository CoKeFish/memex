"""Contrato provider-agnóstico de la capa geo (mapas).

Define el Protocol `GeoProvider` (la abstracción contra la que tipan los callers) y
los tipos que viajan por él (`GeoPoint`, `GeocodeResult`, `TravelEstimate`, `TravelMode`).
Un proveedor concreto (`GoogleMapsProvider`, `OpenRouteServiceProvider`) implementa este
Protocol; los callers NUNCA tipan contra la clase concreta — calca la convención de
`memex.llm.client.LLMClient` / `memex.modules.calendar.providers.base.CalendarProvider`.

`GeoPoint` es SIEMPRE (lat, lng) — el orden humano y el de Google. El swap a/desde el
orden GeoJSON (lng, lat) que usa OpenRouteService vive ENCAPSULADO en `ors.py`, nunca
escapa de ese módulo.

`LocationSource` es el *seam* dejado a propósito para que, en el futuro, la
geolocalización del teléfono enchufe sin tocar este contrato. v0 solo trae la fuente
manual (`ManualLocationSource`): un punto X explícito. La fuente del teléfono se
implementará después (es I/O, por eso `current_location` ya es async).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import ClassVar, Protocol, runtime_checkable


class TravelMode(StrEnum):
    """Modo de viaje. Cada proveedor lo traduce a su vocabulario.

    TRANSIT lo soporta Google pero NO OpenRouteService (que levanta `GeoProviderError`).
    """

    DRIVING = "driving"
    WALKING = "walking"
    CYCLING = "cycling"
    TRANSIT = "transit"


@dataclass(frozen=True)
class GeoPoint:
    """Un punto geográfico, SIEMPRE en orden (lat, lng).

    El orden GeoJSON (lng, lat) de OpenRouteService se normaliza dentro de `ors.py`.
    """

    lat: float
    lng: float

    def as_latlng(self) -> str:
        """Formato `"lat,lng"` que usan los query params de Google (origins/destinations)."""
        return f"{self.lat},{self.lng}"


def haversine_m(a: GeoPoint, b: GeoPoint) -> float:
    """Distancia en línea recta (gran círculo) en metros. Pura; sin red."""
    import math

    r = 6_371_000.0
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp = p2 - p1
    dl = math.radians(b.lng - a.lng)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


@dataclass(frozen=True)
class GeocodeResult:
    """Resultado de geocodificar una dirección → coordenadas + metadata."""

    point: GeoPoint
    formatted_address: str
    #: Google: `place_id`; ORS: `properties.gid`; None si el proveedor no lo da.
    provider_place_id: str | None = None
    #: ORS: `properties.confidence` (0..1); Google no expone confianza → None.
    confidence: float | None = None
    #: Qué clase de cosa es el resultado. Google: `types` del primer resultado («locality»,
    #: «country», «street_address»…); ORS: `properties.layer` («locality», «venue»…). Vacío si el
    #: proveedor no lo dice. Lo usa el catálogo para marcar un lugar como GRUESO (ciudad/país).
    types: tuple[str, ...] = ()


@dataclass(frozen=True)
class TravelEstimate:
    """Estimación de un viaje A→B: duración + distancia (+ duración con tráfico si aplica)."""

    duration_s: int
    distance_m: int
    #: None si el proveedor no modela tráfico (ORS) o si no se pidió `departure_time`.
    duration_in_traffic_s: int | None = None
    mode: TravelMode = TravelMode.DRIVING


@dataclass(frozen=True)
class RouteResult:
    """Una ruta A→B concreta: duración (con tráfico si el proveedor lo modela), distancia y el
    trazado para pintarla. Lo que pide el plan del día (`memex.transport.plan`).

    `duration_s` es la mejor estimación para la hora pedida (con tráfico en DRIVE, con horarios
    en TRANSIT); `static_duration_s` es la misma ruta sin tráfico (None si el proveedor no
    distingue). `polyline` viene codificada con el algoritmo de Google (lo decodifica el mapa).
    `summary` resume el transporte público («B12 (bus) → Línea 1 (metro)»); vacío en otros modos.
    """

    duration_s: int
    distance_m: int
    mode: TravelMode = TravelMode.DRIVING
    static_duration_s: int | None = None
    polyline: str | None = None
    summary: str = ""


@dataclass(frozen=True)
class PlaceResult:
    """Un POI/negocio cercano a un punto — lo que devuelve `nearby_place` (búsqueda de lugares).

    `name` es el nombre del negocio/lugar (ej. "Café del Parque"); siempre presente (si no hubo
    match, `nearby_place` levanta `GeoNotFoundError`).
    """

    name: str
    formatted_address: str
    point: GeoPoint
    provider_place_id: str | None = None
    types: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResolvedPlace:
    """Un punto resuelto a algo legible: la dirección y, si la hay/se pidió, el nombre del POI.

    Combina `reverse_geocode` (dirección) + `nearby_place` (negocio). `name=None` = solo dirección
    (no se encontró/pidió POI). `in_transit=True` = el punto era de movimiento (caminando/en carro):
    se marca SIN llamar a Maps porque el tránsito no es un lugar.
    """

    formatted_address: str
    point: GeoPoint
    name: str | None = None
    provider_place_id: str | None = None
    types: tuple[str, ...] = ()
    in_transit: bool = False


class GeoError(Exception):
    """Base de todos los errores de la capa geo — los callers la atrapan genérica.

    `status_code` es el HTTP status cuando aplica, o 0 para errores lógicos / de
    configuración. Mismo shape que `LLMError`/`CalendarProviderError`.
    """

    def __init__(self, status_code: int, message: str, body: str | None = None) -> None:
        super().__init__(f"geo error {status_code}: {message}")
        self.status_code = status_code
        self.body = body


class GeoConfigError(GeoError):
    """Config inválida o falta la env var de la API key. `status_code=0`."""

    def __init__(self, message: str) -> None:
        super().__init__(0, message)


class GeoProviderError(GeoError):
    """Error REAL del proveedor: REQUEST_DENIED/INVALID_REQUEST, 4xx no-cuota, o red agotada."""


class GeoQuotaError(GeoProviderError):
    """Cuota/rate-limit del proveedor agotada (OVER_QUERY_LIMIT / HTTP 429) — NO reintentable.

    Calca `LLMQuotaError`: el cliente la levanta inmediato y los callers la dejan propagar
    en vez de seguir gastando llamadas.
    """


class GeoNotFoundError(GeoError):
    """Sin resultados (ZERO_RESULTS / `features` vacío / sin ruta) — NO es un fallo de operación.

    Se distingue a propósito de `GeoProviderError`: una dirección que no existe o un par sin
    ruta es un resultado vacío LEGÍTIMO, no un error del proveedor. `status_code=0`.
    """

    def __init__(self, query: str) -> None:
        super().__init__(0, f"no geo result for {query!r}")
        self.query = query


@runtime_checkable
class GeoProvider(Protocol):
    """Interfaz de geocoding + travel-time agnóstica del proveedor.

    Una implementación concreta aísla a su vendor (HTTP, auth, shapes, orden de coords)
    detrás de estos dos métodos. `name` identifica al proveedor para logging/registry.
    """

    name: ClassVar[str]

    async def geocode(self, address: str) -> GeocodeResult:
        """Dirección/lugar → `GeocodeResult`. `GeoNotFoundError` si no hay match."""
        ...

    async def travel_estimate(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        *,
        mode: TravelMode = TravelMode.DRIVING,
        departure_time: datetime | None = None,
    ) -> TravelEstimate:
        """Estima el viaje origin→destination.

        `departure_time` (aware) pide una estimación con tráfico para esa hora; los
        proveedores que no lo soporten lo IGNORAN (con warning) y devuelven
        `duration_in_traffic_s=None`. `GeoNotFoundError` si no hay ruta.
        """
        ...

    async def reverse_geocode(self, point: GeoPoint) -> GeocodeResult:
        """Coordenadas → dirección (el inverso de `geocode`). `GeoNotFoundError` si no hay match."""
        ...

    async def nearby_place(
        self,
        point: GeoPoint,
        *,
        radius_m: float = 50.0,
        included_types: tuple[str, ...] | None = None,
    ) -> PlaceResult:
        """El POI/negocio más cercano al punto (restaurante, tienda, …).

        `GeoNotFoundError` si no hay ninguno en el radio. Proveedores sin búsqueda de negocios
        (OpenRouteService) levantan `GeoProviderError`.
        """
        ...

    async def aclose(self) -> None:
        """Cierra el cliente HTTP subyacente. Llamar al terminar (o usar `async with`)."""
        ...


@runtime_checkable
class RouteProvider(Protocol):
    """Capacidad OPCIONAL de un proveedor: la ruta completa (trazado + duración a una hora dada).

    Separada de `GeoProvider` a propósito: el plan del día funciona con cualquier `GeoProvider`
    (solo duración, vía `travel_estimate`) y gana el trazado y los horarios de transporte público
    cuando el proveedor también implementa esto (Google, Routes API). `arrival_time` solo lo
    honra TRANSIT («quiero llegar a las»); los demás modos usan `departure_time`.
    """

    async def route(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        *,
        mode: TravelMode = TravelMode.DRIVING,
        departure_time: datetime | None = None,
        arrival_time: datetime | None = None,
    ) -> RouteResult:
        """Ruta origin→destination. `GeoNotFoundError` si no hay ruta."""
        ...


@runtime_checkable
class LocationSource(Protocol):
    """Fuente de la ubicación "actual" del usuario — el punto de partida X de un viaje.

    SEAM dejado a propósito: hoy solo existe `ManualLocationSource`; mañana una fuente
    de geolocalización del teléfono implementará este mismo Protocol sin tocar el resto.
    `async` porque la fuente real hará I/O.
    """

    async def current_location(self) -> GeoPoint: ...


class ManualLocationSource:
    """Fuente de ubicación manual: devuelve un punto X fijo y explícito.

    Única implementación de `LocationSource` en v0. La provee el CLI (`--from-point`) o
    cualquier caller que ya conozca el origen.
    """

    def __init__(self, point: GeoPoint) -> None:
        self._point = point

    async def current_location(self) -> GeoPoint:
        return self._point
