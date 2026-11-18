"""Catálogo de LUGARES del usuario (`geo_places`) + resolución texto→lugar con caché.

Este módulo es el SINGLE-WRITER del catálogo. Los dominios (calendario y finanzas) referencian
lugares por FK — geo no conoce dominios por nombre (patrón identidades): el lugar es dato
canónico transversal y la correlación rica la teje el grafo de relaciones.

Dedupe en dos niveles (pedido del dueño):
- `geo_place_resolutions` cachea cada TEXTO normalizado ya resuelto (mismo texto = 0 llamadas a
  Maps). `place_id NULL` = ZERO_RESULTS cacheado: tampoco se reintenta.
- el UNIQUE parcial por `provider_place_id` colapsa grafías distintas del MISMO lugar en una
  sola fila del catálogo ("Gabriel Giraldo S.J. 3-507" y "gabriel giraldo 3-507" → un lugar).

OJO homónimos: `memex.geo.service.resolve_place` (coordenada→POI, para pings) es OTRA cosa — por
eso este módulo NO se exporta desde `memex.geo.__init__`; importarlo calificado
(`from memex.geo import places`). Ídem `geo_place_cache` (caché GLOBAL por celda del reverse
geocoding) vs `geo_place_resolutions` (caché POR USUARIO por texto, de acá).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection, Row

from memex.geo.client import GeoNotFoundError, GeoPoint, GeoProvider
from memex.geo.service import geocode_address
from memex.logging import get_logger
from memex.modules.contract import normalize

_log = get_logger("memex.geo.places")

#: Tipos del proveedor que describen un ÁREA (país, región, ciudad, barrio, código postal), no
#: un sitio: Google `types` del geocoding y `layer` de Pelias (ORS). Un lugar así queda en el
#: catálogo marcado `coarse`: sirve para «dónde estuvo», no como destino de un viaje.
COARSE_TYPES = frozenset(
    {
        "country",
        "continent",
        "administrative_area_level_1",
        "administrative_area_level_2",
        "administrative_area_level_3",
        "administrative_area_level_4",
        "locality",
        "sublocality",
        "sublocality_level_1",
        "neighborhood",
        "colloquial_area",
        "postal_code",
        "postal_town",
        # Pelias / ORS
        "region",
        "macroregion",
        "county",
        "macrocounty",
        "localadmin",
        "borough",
        "neighbourhood",
        "postalcode",
        "dependency",
    }
)


def is_coarse(types: Iterable[str]) -> bool:
    """¿El resultado describe un área y no un sitio? Basta un tipo de área."""
    return any(t in COARSE_TYPES for t in types)


def fold(text_: str) -> str:
    """Forma comparable de un texto de lugar: sin acentos, minúsculas, puntuación → espacio,
    espacios colapsados. Es la clave de los alias («Ingeniería» ~ «ingenieria»)."""
    ascii_ = unicodedata.normalize("NFKD", text_).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", ascii_.casefold()).split())


#: Palabras que, solas o en el texto, dicen que el «lugar» es una reunión remota, no un sitio.
_VIRTUAL_WORDS = frozenset(
    {"virtual", "online", "remoto", "remota", "zoom", "meet", "teams", "webex", "webinar"}
)


def is_virtual_location(location: str) -> bool:
    """`True` si el texto no describe un sitio físico: un enlace, o una palabra de reunión remota
    («Modalidad virtual», «Zoom»). No se geocodifica ni cuenta como destino sin resolver."""
    low = location.strip().lower()
    if not low:
        return False
    if "://" in low or "www." in low:
        return True
    return any(w in _VIRTUAL_WORDS for w in fold(low).split())


#: Textos que dicen «presencial» o «todavía no se sabe» sin nombrar ningún sitio. Visto en el
#: calendario real («In Person»): Maps no tiene nada que buscar y el compromiso está, en los
#: hechos, sin lugar.
_PLACEHOLDER_LOCATIONS = frozenset(
    {
        "in person",
        "presencial",
        "por confirmar",
        "por definir",
        "a confirmar",
        "lugar por confirmar",
        "tbd",
        "tba",
        "n a",
        "na",
    }
)


def is_placeholder_location(location: str) -> bool:
    """`True` si el texto entero es un relleno («In Person», «Por confirmar»): no hay sitio que
    resolver; el compromiso cuenta como *sin lugar*."""
    return fold(location) in _PLACEHOLDER_LOCATIONS


@dataclass(frozen=True)
class PlaceRecord:
    """Una fila del catálogo, tal como la consumen los dominios (calendario, CLI)."""

    id: int
    name: str
    formatted_address: str
    lat: float
    lng: float
    provider: str
    provider_place_id: str | None
    source: str
    created_at: datetime
    #: El proveedor devolvió un área (ciudad/país): no es destino de un viaje.
    coarse: bool = False


_PLACE_COLUMNS = (
    "id, name, formatted_address, lat, lng, provider, provider_place_id, source, created_at, coarse"
)


def _record(row: Row[Any]) -> PlaceRecord:
    m = row._mapping
    return PlaceRecord(
        id=int(m["id"]),
        name=str(m["name"]),
        formatted_address=str(m["formatted_address"]),
        lat=float(m["lat"]),
        lng=float(m["lng"]),
        provider=str(m["provider"]),
        provider_place_id=(
            str(m["provider_place_id"]) if m["provider_place_id"] is not None else None
        ),
        source=str(m["source"]),
        created_at=m["created_at"],
        coarse=bool(m["coarse"]),
    )


def get_place(conn: Connection, user_id: int, place_id: int) -> PlaceRecord | None:
    row = conn.execute(
        text(f"SELECT {_PLACE_COLUMNS} FROM geo_places WHERE id = :pid AND user_id = :uid"),
        {"pid": place_id, "uid": user_id},
    ).first()
    return _record(row) if row is not None else None


def get_places(conn: Connection, user_id: int, ids: Iterable[int]) -> dict[int, PlaceRecord]:
    """Varios lugares del catálogo por id, en un solo viaje a la DB (los que no existan faltan)."""
    wanted = sorted({int(i) for i in ids})
    if not wanted:
        return {}
    rows = conn.execute(
        text(f"SELECT {_PLACE_COLUMNS} FROM geo_places WHERE user_id = :uid AND id = ANY(:ids)"),
        {"uid": user_id, "ids": wanted},
    ).all()
    return {int(r._mapping["id"]): _record(r) for r in rows}


def find_places_by_name(conn: Connection, user_id: int, name: str) -> list[PlaceRecord]:
    """Los lugares del catálogo cuyo `name` es `name` (sin acentos ni mayúsculas). Es cómo el
    dueño refiere un lugar desde la CLI o el asistente — nunca por id."""
    rows = conn.execute(
        text(f"SELECT {_PLACE_COLUMNS} FROM geo_places WHERE user_id = :uid ORDER BY id"),
        {"uid": user_id},
    ).all()
    wanted = fold(name)
    return [_record(r) for r in rows if fold(str(r._mapping["name"])) == wanted]


def _cached_resolution(conn: Connection, user_id: int, query_norm: str) -> tuple[bool, int | None]:
    """(hay_fila, place_id) — la fila puede existir con `place_id NULL` (ZERO_RESULTS cacheado)."""
    row = conn.execute(
        text("SELECT place_id FROM geo_place_resolutions WHERE user_id = :uid AND query_norm = :q"),
        {"uid": user_id, "q": query_norm},
    ).first()
    if row is None:
        return False, None
    return True, (int(row[0]) if row[0] is not None else None)


def _cache_resolution(
    conn: Connection, user_id: int, query_norm: str, place_id: int | None
) -> None:
    conn.execute(
        text(
            """
            INSERT INTO geo_place_resolutions (user_id, query_norm, place_id)
            VALUES (:uid, :q, :pid)
            ON CONFLICT (user_id, query_norm) DO UPDATE
              SET place_id = EXCLUDED.place_id, resolved_at = NOW()
            """
        ),
        {"uid": user_id, "q": query_norm, "pid": place_id},
    )


def _upsert_place(
    conn: Connection,
    user_id: int,
    *,
    name: str,
    formatted_address: str,
    lat: float,
    lng: float,
    provider: str,
    provider_place_id: str | None,
    source: str,
    coarse: bool = False,
) -> tuple[int, bool]:
    """Upsert de UNA fila del catálogo → `(place_id, created)`. Con `provider_place_id` colapsa
    por el UNIQUE parcial; sin él, fila suelta. Lo comparten `resolve_place` (texto geocodificado,
    source='geocode'), `upsert_place_from_poi` (POI de un ping GPS, source='gps') y `add_anchor`
    (declarado por el dueño, source='ancla')."""
    params = {
        "uid": user_id,
        "name": name,
        "addr": formatted_address,
        "lat": lat,
        "lng": lng,
        "prov": provider,
        "pid": provider_place_id,
        "source": source,
        "coarse": coarse,
    }
    if provider_place_id is not None:
        # `DO UPDATE` no-op deliberado: garantiza RETURNING bajo concurrencia (scheduler y
        # «Sincronizar ahora» pueden consolidar a la vez). En colisión NO se pisa nada: ni el
        # name (el primer texto que lo resolvió gana) ni address/coords/source (estables).
        row = conn.execute(
            text(
                """
                INSERT INTO geo_places
                  (user_id, name, formatted_address, lat, lng, provider, provider_place_id,
                   source, coarse)
                VALUES (:uid, :name, :addr, :lat, :lng, :prov, :pid, :source, :coarse)
                ON CONFLICT (user_id, provider, provider_place_id)
                  WHERE provider_place_id IS NOT NULL
                  DO UPDATE SET provider_place_id = EXCLUDED.provider_place_id
                RETURNING id, (xmax = 0) AS created
                """
            ),
            params,
        ).first()
        assert row is not None  # RETURNING siempre devuelve con el DO UPDATE no-op
        return int(row[0]), bool(row[1])
    # Proveedor sin id estable → fila suelta (no colapsa grafías; documentado).
    place_id = int(
        conn.execute(
            text(
                """
                INSERT INTO geo_places
                  (user_id, name, formatted_address, lat, lng, provider, source, coarse)
                VALUES (:uid, :name, :addr, :lat, :lng, :prov, :source, :coarse)
                RETURNING id
                """
            ),
            params,
        ).scalar_one()
    )
    return place_id, True


async def resolve_place(
    conn: Connection, user_id: int, query_text: str, provider: GeoProvider
) -> int | None:
    """Resuelve un texto de lugar contra el catálogo (resolve-or-create, como identidades).

    Caché primero (incluido el NULL de ZERO_RESULTS: no se reintenta); miss → geocodifica el
    texto CRUDO (el normalizado es solo clave de caché) → upsert del lugar por
    `provider_place_id` (colisión = conservar TODO estable: el `name` del primer texto gana) →
    cachea la resolución. `GeoQuotaError`/`GeoProviderError`/`GeoConfigError` PROPAGAN (el
    caller decide cortar el lote); solo `GeoNotFoundError` se absorbe como NULL cacheado."""
    query_norm = normalize(query_text)
    if not query_norm:
        return None

    hit, cached = _cached_resolution(conn, user_id, query_norm)
    if hit:
        _log.info("geo.places.resolution_hit", user_id=user_id, place_id=cached)
        return cached

    try:
        result = await geocode_address(provider, query_text)
    except GeoNotFoundError:
        _cache_resolution(conn, user_id, query_norm, None)
        _log.info("geo.places.resolution_cached", user_id=user_id, place_id=None)
        return None

    name = query_text.strip()
    place_id, created = _upsert_place(
        conn,
        user_id,
        name=name,
        formatted_address=result.formatted_address,
        lat=result.point.lat,
        lng=result.point.lng,
        provider=provider.name,
        provider_place_id=result.provider_place_id,
        source="geocode",
        coarse=is_coarse(result.types),
    )
    if created:
        _log.info(
            "geo.places.created",
            user_id=user_id,
            place_id=place_id,
            name=name,
            coarse=is_coarse(result.types),
        )
    _cache_resolution(conn, user_id, query_norm, place_id)
    _log.info("geo.places.resolution_cached", user_id=user_id, place_id=place_id)
    return place_id


def upsert_place_from_poi(
    conn: Connection,
    user_id: int,
    *,
    name: str,
    formatted_address: str,
    lat: float,
    lng: float,
    provider: str,
    provider_place_id: str | None,
    source: str = "gps",
) -> int:
    """Da de alta (o colapsa) en el catálogo un lugar que YA viene resuelto a coordenadas/POI —
    el reverse geocoding de un ping GPS (seam de finanzas). Sin red y sin tocar
    `geo_place_resolutions` (no hay texto de búsqueda: la identidad es el `provider_place_id`
    cuando el POI lo trae; sin él, fila suelta). `source` distingue cómo nació la fila
    ('gps' vs 'geocode'); la columna no tiene CHECK a propósito."""
    place_id, created = _upsert_place(
        conn,
        user_id,
        name=name,
        formatted_address=formatted_address,
        lat=lat,
        lng=lng,
        provider=provider,
        provider_place_id=provider_place_id,
        source=source,
    )
    if created:
        _log.info(
            "geo.places.created", user_id=user_id, place_id=place_id, name=name, source=source
        )
    return place_id


#: `source` de un lugar que el dueño declaró como referencia («Casa», «Universidad»). Es lo que
#: permite elegir por cercanía sin tener un solo ping de GPS.
ANCHOR_SOURCE = "ancla"


async def add_anchor(
    conn: Connection,
    user_id: int,
    *,
    name: str,
    address: str | None = None,
    point: GeoPoint | None = None,
    provider: GeoProvider | None = None,
    aliases: Sequence[str] = (),
) -> dict[str, Any]:
    """Declara un lugar de referencia y lo guarda como `ancla`, con sus alias.

    Con `point` (coordenadas que el dueño ya tiene, p. ej. de un export de Maps) no se llama al
    proveedor; con solo `address` se geocodifica una vez (`provider` obligatorio). Un ancla con el
    mismo nombre se reemplaza (mudarse es normal); sus alias viejos se van con ella (CASCADE) y se
    vuelven a declarar con la nueva. Devuelve la fila. Los errores del proveedor propagan: sin
    geocodificación no hay ancla, mejor decirlo que guardar basura.
    """
    clean_name = " ".join(name.split())
    if not clean_name:
        raise ValueError("el nombre del lugar no puede estar vacío")
    if point is not None:
        formatted_address = " ".join((address or "").split())
    elif address:
        if provider is None:
            raise ValueError("geocodificar la dirección requiere un proveedor de mapas")
        result = await geocode_address(provider, address)
        point = result.point
        formatted_address = result.formatted_address
    else:
        raise ValueError("un ancla necesita dirección o coordenadas")
    conn.execute(
        text(
            "DELETE FROM geo_places WHERE user_id = :uid AND source = :src "
            "AND lower(name) = lower(:name)"
        ),
        {"uid": user_id, "src": ANCHOR_SOURCE, "name": clean_name},
    )
    place_id, _ = _upsert_place(
        conn,
        user_id,
        name=clean_name,
        formatted_address=formatted_address,
        lat=point.lat,
        lng=point.lng,
        provider=provider.name if provider is not None else "manual",
        provider_place_id=None,  # las anclas no colapsan con los lugares de eventos/pagos
        source=ANCHOR_SOURCE,
    )
    added = add_aliases(conn, user_id, place_id, aliases)
    _log.info(
        "geo.places.anchor", user_id=user_id, place_id=place_id, name=clean_name, aliases=added
    )
    return {
        "id": place_id,
        "name": clean_name,
        "formatted_address": formatted_address,
        "lat": point.lat,
        "lng": point.lng,
        "aliases": list_aliases(conn, user_id, place_id),
    }


# ----- alias: cómo el dueño nombra sus lugares ------------------------------------------ #
# Un alias es un texto que, si aparece en el `location` de un compromiso (por palabra completa,
# sin acentos ni mayúsculas), lo resuelve a ese lugar SIN llamar a Maps. Es la regla
# determinista para los lugares que el proveedor no conoce («Edificio de Ingeniería») o que
# resuelve mal. La última declaración del dueño gana: re-declarar un alias lo re-apunta.

#: Un alias más corto que esto empareja de más («sede», «aula»): se rechaza al declararlo.
MIN_ALIAS_LEN = 4


def add_aliases(conn: Connection, user_id: int, place_id: int, aliases: Iterable[str]) -> int:
    """Declara alias para un lugar del catálogo. Devuelve cuántos quedaron escritos (los
    repetidos dentro de la misma lista cuentan una vez). `ValueError` si un alias es demasiado
    corto para ser seguro."""
    written = 0
    seen: set[str] = set()
    for alias in aliases:
        clean = " ".join(alias.split())
        norm = fold(clean)
        if len(norm) < MIN_ALIAS_LEN:
            raise ValueError(
                f"el alias {clean!r} es demasiado corto (mínimo {MIN_ALIAS_LEN} caracteres)"
            )
        if norm in seen:
            continue
        seen.add(norm)
        conn.execute(
            text(
                """
                INSERT INTO geo_place_aliases (user_id, place_id, alias, alias_norm)
                VALUES (:uid, :pid, :alias, :norm)
                ON CONFLICT (user_id, alias_norm)
                  DO UPDATE SET place_id = EXCLUDED.place_id, alias = EXCLUDED.alias
                """
            ),
            {"uid": user_id, "pid": place_id, "alias": clean, "norm": norm},
        )
        written += 1
    if written:
        _log.info("geo.places.aliases", user_id=user_id, place_id=place_id, written=written)
    return written


def remove_aliases(conn: Connection, user_id: int, place_id: int, aliases: Iterable[str]) -> int:
    """Quita alias de un lugar (por su forma comparable). Devuelve cuántos borró. Lo que el alias
    había apuntado lo deshace la próxima consolidación del calendario (`_alias_pass`): una fila
    que apunta a un ancla sin que ningún alias la justifique vuelve a resolverse por Maps/caché."""
    norms = sorted({fold(a) for a in aliases if fold(a)})
    if not norms:
        return 0
    result = conn.execute(
        text(
            "DELETE FROM geo_place_aliases WHERE user_id = :uid AND place_id = :pid "
            "AND alias_norm = ANY(:norms)"
        ),
        {"uid": user_id, "pid": place_id, "norms": norms},
    )
    removed = int(result.rowcount or 0)
    if removed:
        _log.info("geo.places.aliases_removed", user_id=user_id, place_id=place_id, removed=removed)
    return removed


def list_aliases(conn: Connection, user_id: int, place_id: int) -> list[str]:
    rows = conn.execute(
        text(
            "SELECT alias FROM geo_place_aliases WHERE user_id = :uid AND place_id = :pid "
            "ORDER BY id"
        ),
        {"uid": user_id, "pid": place_id},
    ).all()
    return [str(r[0]) for r in rows]


def load_aliases(conn: Connection, user_id: int) -> list[tuple[str, int]]:
    """`(alias_norm, place_id)` del usuario, del más largo al más corto (el orden en que se
    prueban: el alias más específico gana). Para cargarlos una vez por corrida."""
    rows = conn.execute(
        text(
            "SELECT alias_norm, place_id FROM geo_place_aliases WHERE user_id = :uid "
            "ORDER BY length(alias_norm) DESC, id"
        ),
        {"uid": user_id},
    ).all()
    return [(str(a), int(p)) for a, p in rows]


def match_alias(
    conn: Connection,
    user_id: int,
    location: str,
    *,
    aliases: Sequence[tuple[str, int]] | None = None,
) -> PlaceRecord | None:
    """El lugar cuyo alias aparece en `location` (palabra completa, sin acentos ni mayúsculas);
    si varios aparecen, gana el más largo (el más específico). None si ninguno. Sin red.
    `aliases` = la lista de `load_aliases` ya cargada (opcional)."""
    haystack = f" {fold(location)} "
    if not haystack.strip():
        return None
    for alias_norm, place_id in aliases if aliases is not None else load_aliases(conn, user_id):
        if f" {alias_norm} " in haystack:
            return get_place(conn, user_id, place_id)
    return None


def list_anchors(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    """Los lugares de referencia del dueño, en el orden en que los declaró."""
    rows = conn.execute(
        text(
            "SELECT id, name, formatted_address, lat, lng FROM geo_places "
            "WHERE user_id = :uid AND source = :src ORDER BY id"
        ),
        {"uid": user_id, "src": ANCHOR_SOURCE},
    ).mappings()
    return [dict(r) for r in rows]


def list_places(conn: Connection, user_id: int, *, limit: int = 100) -> list[dict[str, Any]]:
    """Inventario del catálogo con cuántas referencias entrantes tiene cada lugar por dominio:
    eventos de calendario (`event_count`) y pagos consolidados (`payment_count`).

    La lectura cross-tabla es deliberada (contar referencias entrantes es inventario, no
    acoplamiento): geo sigue sin escribir ni conocer la semántica del dominio. `COUNT(DISTINCT)`
    porque los dos LEFT JOIN multiplican filas entre sí (eventos x pagos del mismo lugar)."""
    rows = (
        conn.execute(
            text(
                """
                SELECT p.id, p.name, p.formatted_address, p.lat, p.lng, p.provider,
                       p.provider_place_id, p.source, p.created_at, p.coarse,
                       COUNT(DISTINCT c.id) AS event_count,
                       COUNT(DISTINCT f.id) AS payment_count,
                       COALESCE((SELECT array_agg(a.alias ORDER BY a.id)
                                 FROM geo_place_aliases a WHERE a.place_id = p.id),
                                ARRAY[]::text[]) AS aliases
                FROM geo_places p
                LEFT JOIN mod_calendar_consolidated c
                       ON c.place_id = p.id AND c.user_id = p.user_id AND NOT c.deleted
                LEFT JOIN mod_finance_consolidated f
                       ON f.place_id = p.id AND f.user_id = p.user_id AND NOT f.deleted
                WHERE p.user_id = :uid
                GROUP BY p.id
                ORDER BY COUNT(DISTINCT c.id) + COUNT(DISTINCT f.id) DESC, p.id
                LIMIT :limit
                """
            ),
            {"uid": user_id, "limit": limit},
        )
        .mappings()
        .all()
    )
    return [
        {
            "id": int(r["id"]),
            "name": r["name"],
            "formatted_address": r["formatted_address"],
            "lat": float(r["lat"]),
            "lng": float(r["lng"]),
            "provider": r["provider"],
            "provider_place_id": r["provider_place_id"],
            "source": r["source"],
            "created_at": r["created_at"],
            "coarse": bool(r["coarse"]),
            "aliases": [str(a) for a in r["aliases"]],
            "event_count": int(r["event_count"]),
            "payment_count": int(r["payment_count"]),
        }
        for r in rows
    ]
