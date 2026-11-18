"""CLI `memex-geo` — usar la capa de mapas determinista desde la terminal.

Subcomandos:
  geocode  — dirección/lugar → coordenadas (con cualquiera de los proveedores).
  trip     — tiempo y distancia estimados de un viaje A→B, partiendo de un punto X
             explícito (`--from-point`, ejercita el seam `LocationSource`) o de una
             dirección de origen (`--from`), con `--depart` opcional para una hora futura.
  places   — el CATÁLOGO de lugares del usuario (`geo_places`) con cuántos eventos de
             calendario y pagos consolidados referencian cada uno. Solo DB: no necesita
             key de Maps. Subcomandos: `add` (declarar un ancla: Casa, Universidad… con
             --address o --point y sus --alias), `alias` (sumar alias a un lugar por su
             nombre) y `coverage` (qué compromisos próximos tienen destino resuelto y qué
             textos faltan).

Server-side: `geocode`/`trip`/`place` hablan con el proveedor vía httpx (key por env var,
Doppler → correr con `doppler run -- memex-geo ...`); `places` habla con la DB de memex.

Exit code 0 si OK; 1 si error del proveedor/config; 2 si argumentos inválidos.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime

from dotenv import load_dotenv

from memex.core.localtime import LOCAL_TZ
from memex.db import connection
from memex.geo import (
    GeocodeResult,
    GeoConfigError,
    GeoError,
    GeoNotFoundError,
    GeoPoint,
    ManualLocationSource,
    ResolvedPlace,
    TravelEstimate,
    TravelMode,
    add_anchor,
    build_provider_from_env,
    estimate_trip,
    estimate_trip_from_source,
    geocode_address,
    known_providers,
    resolve_place,
    reverse_geocode,
)
from memex.geo.coverage import SIN_RESOLVER, STATUSES, coverage
from memex.geo.places import (
    add_aliases,
    find_places_by_name,
    list_aliases,
    list_places,
    remove_aliases,
)
from memex.geo.store import PingInput, insert_pings
from memex.logging import get_logger, setup_logging


def _safe(text_: str) -> str:
    """Sanea un string para el encoding de la consola actual (cp1252 en Windows)."""
    enc = sys.stdout.encoding or "utf-8"
    return text_.encode(enc, errors="replace").decode(enc, errors="replace")


def _say(msg: str, *, err: bool = False) -> None:
    print(_safe(msg), file=sys.stderr if err else sys.stdout)


def _parse_point(value: str | None) -> GeoPoint | None:
    """Parsea `"lat,lng"` → GeoPoint, o None si no matchea ese formato."""
    if not value:
        return None
    parts = value.split(",")
    if len(parts) != 2:
        return None
    try:
        return GeoPoint(float(parts[0].strip()), float(parts[1].strip()))
    except ValueError:
        return None


def _fmt_distance(meters: int) -> str:
    return f"{meters / 1000:.1f} km" if meters >= 1000 else f"{meters} m"


def _fmt_duration(seconds: int) -> str:
    minutes, _ = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min" if minutes else f"{seconds} s"


def _build_parser() -> argparse.ArgumentParser:
    # Args compartidos en un parent parser → se aceptan DESPUÉS del subcomando
    # (`memex-geo geocode --provider ors`), que es la posición natural.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--provider",
        choices=known_providers(),
        default=None,
        help="Proveedor de mapas (default: MEMEX_GEO_PROVIDER o 'google').",
    )
    common.add_argument("--json", action="store_true", help="Salida JSON (machine-readable).")

    parser = argparse.ArgumentParser(prog="memex-geo")
    sub = parser.add_subparsers(dest="cmd", required=True)

    geo_p = sub.add_parser("geocode", parents=[common], help="Dirección/lugar → coordenadas.")
    geo_p.add_argument("--address", required=True, help="Dirección o lugar a geocodificar.")

    trip_p = sub.add_parser(
        "trip",
        parents=[common],
        help="Tiempo y distancia estimados de un viaje A→B.",
        epilog="Una coordenada que empieza con '-' (lat/long negativa) se pasa con '=': "
        "--from-point=-34.6,-58.4 o --to=-34.8,-58.5.",
    )
    trip_p.add_argument("--from", dest="from_addr", help="Origen (dirección o 'lat,lng').")
    trip_p.add_argument(
        "--from-point",
        dest="from_point",
        help="Punto X de referencia 'lat,lng' (gana sobre --from; ejercita LocationSource).",
    )
    trip_p.add_argument(
        "--to", dest="to_addr", required=True, help="Destino (dirección o 'lat,lng')."
    )
    trip_p.add_argument(
        "--mode",
        choices=[m.value for m in TravelMode],
        default=TravelMode.DRIVING.value,
        help="Modo de viaje (default driving).",
    )
    trip_p.add_argument(
        "--depart",
        default=None,
        help="Hora de salida ISO 8601 con zona (ej. 2026-06-03T08:00:00-05:00) para tráfico.",
    )

    place_p = sub.add_parser(
        "place",
        parents=[common],
        help="Coordenadas → dirección + nombre de lugar (POI).",
        epilog="Una coordenada que empieza con '-' se pasa con '=': --point=-34.6,-58.4.",
    )
    place_p.add_argument(
        "--point", required=True, help="Punto 'lat,lng' a resolver (ej. 4.65,-74.05)."
    )
    place_p.add_argument(
        "--reverse-only",
        action="store_true",
        help="Solo dirección (reverse geocoding), sin buscar el nombre del negocio/POI.",
    )
    place_p.add_argument(
        "--radius",
        type=float,
        default=50.0,
        help="Radio en metros para buscar el POI más cercano (default 50).",
    )

    places_p = sub.add_parser(
        "places",
        help="Catálogo de lugares del usuario (geo_places) + cuántos eventos/pagos lo refieren.",
    )
    places_p.add_argument("--user", type=int, default=1, help="User id (default 1).")
    places_p.add_argument("--limit", type=int, default=50, help="Máximo de lugares (default 50).")
    places_p.add_argument("--json", action="store_true", help="Salida JSON (última línea).")
    places_sub = places_p.add_subparsers(dest="places_cmd")
    add_p = places_sub.add_parser(
        "add",
        help="Declara un lugar de referencia (Casa, Universidad, Trabajo) con sus alias: con "
        "--address se geocodifica una vez; con --point no se llama a Maps.",
        epilog="Una coordenada que empieza con '-' se pasa con '=': --point=4.65,-74.05.",
    )
    add_p.add_argument("--name", required=True, help='Cómo lo llamás ("Casa").')
    add_p.add_argument("--address", default=None, help="Dirección completa con ciudad.")
    add_p.add_argument("--point", default=None, help="Coordenadas 'lat,lng' (sin llamar a Maps).")
    add_p.add_argument(
        "--alias",
        action="append",
        default=[],
        help="Texto que nombra este lugar en el calendario (repetible): "
        '--alias "Edificio Norte" --alias "Auditorio Principal".',
    )
    add_p.add_argument("--provider", default=None, help="Proveedor de geocoding (default env).")

    alias_p = places_sub.add_parser(
        "alias",
        help="Suma alias a un lugar ya declarado, por su nombre: si un compromiso dice ese texto, "
        "es este lugar (sin Maps).",
    )
    alias_p.add_argument("--name", required=True, help="Nombre del lugar en el catálogo.")
    alias_p.add_argument("aliases", nargs="+", metavar="ALIAS", help="Uno o más alias.")
    alias_p.add_argument(
        "--remove",
        action="store_true",
        help="Quitar esos alias en vez de sumarlos (un alias que emparejó de más). Lo que "
        "habían apuntado se deshace en la próxima consolidación del calendario.",
    )

    cov_p = places_sub.add_parser(
        "coverage",
        help="Compromisos próximos y su destino: resuelto, grueso (ciudad/país), virtual, "
        "sin lugar o sin resolver (falta ancla/alias). Solo DB.",
    )
    cov_p.add_argument("--days", type=int, default=14, help="Horizonte en días (default 14).")
    cov_p.add_argument(
        "--from", dest="from_date", default=None, help="Fecha inicial YYYY-MM-DD (default hoy)."
    )

    ping_p = sub.add_parser(
        "ping",
        help="Inyecta un ping de ubicación (emisor de prueba; simula la app móvil; solo DB).",
        epilog="Una coordenada que empieza con '-' se pasa con '=': --point=-34.6,-58.4.",
    )
    ping_p.add_argument(
        "--point", required=True, help="Ubicación 'lat,lng' a registrar (ej. 4.65,-74.05)."
    )
    ping_p.add_argument("--user", type=int, default=1, help="User id (default 1).")
    ping_p.add_argument(
        "--captured-at",
        default=None,
        help="Instante ISO 8601 con zona (ej. 2026-06-17T14:00:00-05:00); default: ahora.",
    )
    ping_p.add_argument(
        "--source",
        choices=["device", "manual", "inferred"],
        default="device",
        help="Origen del ping (default device).",
    )
    return parser


def _print_geocode(result: GeocodeResult, *, as_json: bool) -> None:
    if as_json:
        _say(
            json.dumps(
                {
                    "lat": result.point.lat,
                    "lng": result.point.lng,
                    "formatted_address": result.formatted_address,
                    "place_id": result.provider_place_id,
                    "confidence": result.confidence,
                }
            )
        )
        return
    _say(result.formatted_address)
    _say(f"  {result.point.lat:.6f}, {result.point.lng:.6f}")
    if result.confidence is not None:
        _say(f"  confianza: {result.confidence}")
    if result.provider_place_id:
        _say(f"  place_id: {result.provider_place_id}")


def _print_trip(estimate: TravelEstimate, *, departure_requested: bool, as_json: bool) -> None:
    if as_json:
        _say(
            json.dumps(
                {
                    "duration_s": estimate.duration_s,
                    "distance_m": estimate.distance_m,
                    "duration_in_traffic_s": estimate.duration_in_traffic_s,
                    "mode": estimate.mode.value,
                }
            )
        )
        return
    _say(f"Distancia: {_fmt_distance(estimate.distance_m)}")
    _say(f"Duración:  {_fmt_duration(estimate.duration_s)}")
    if estimate.duration_in_traffic_s is not None:
        _say(f"Con tráfico: {_fmt_duration(estimate.duration_in_traffic_s)}")
    elif departure_requested:
        _say("(el proveedor no devolvió estimación con tráfico para esa hora)")


def _print_place(place: ResolvedPlace, *, as_json: bool) -> None:
    if as_json:
        _say(
            json.dumps(
                {
                    "name": place.name,
                    "formatted_address": place.formatted_address,
                    "lat": place.point.lat,
                    "lng": place.point.lng,
                    "place_id": place.provider_place_id,
                    "types": list(place.types),
                    "in_transit": place.in_transit,
                }
            )
        )
        return
    if place.name:
        _say(place.name)
    if place.formatted_address:
        _say(f"  {place.formatted_address}")
    if place.types:
        _say(f"  tipos: {', '.join(place.types)}")
    if not place.name and not place.formatted_address:
        _say("(sin resultado)")


async def _cmd_geocode(args: argparse.Namespace) -> int:
    provider = build_provider_from_env(provider=args.provider)
    try:
        result = await geocode_address(provider, args.address)
    finally:
        await provider.aclose()
    _print_geocode(result, as_json=args.json)
    return 0


async def _cmd_trip(args: argparse.Namespace) -> int:
    mode = TravelMode(args.mode)

    departure_time: datetime | None = None
    if args.depart:
        try:
            departure_time = datetime.fromisoformat(args.depart)
        except ValueError:
            _say(f"--depart inválido: {args.depart!r} (usá ISO 8601 con zona).", err=True)
            return 2
        if departure_time.tzinfo is None:
            _say("Aviso: --depart sin zona horaria; se interpreta en hora local.", err=True)

    if not args.from_addr and not args.from_point:
        _say("Indicá el origen con --from o --from-point.", err=True)
        return 2
    from_point = _parse_point(args.from_point) if args.from_point else None
    if args.from_point and from_point is None:
        _say("--from-point debe ser 'lat,lng' (ej. -34.60,-58.38).", err=True)
        return 2

    provider = build_provider_from_env(provider=args.provider)
    try:
        destination = (
            _parse_point(args.to_addr) or (await geocode_address(provider, args.to_addr)).point
        )
        if from_point is not None:
            estimate = await estimate_trip_from_source(
                provider,
                ManualLocationSource(from_point),
                destination,
                mode=mode,
                departure_time=departure_time,
            )
        else:
            origin = (
                _parse_point(args.from_addr)
                or (await geocode_address(provider, args.from_addr)).point
            )
            estimate = await estimate_trip(
                provider,
                origin=origin,
                destination=destination,
                mode=mode,
                departure_time=departure_time,
            )
    finally:
        await provider.aclose()

    _print_trip(estimate, departure_requested=args.depart is not None, as_json=args.json)
    return 0


async def _cmd_place(args: argparse.Namespace) -> int:
    point = _parse_point(args.point)
    if point is None:
        _say("--point debe ser 'lat,lng' (ej. 4.65,-74.05).", err=True)
        return 2
    provider = build_provider_from_env(provider=args.provider)
    try:
        if args.reverse_only:
            rg = await reverse_geocode(provider, point)
            place = ResolvedPlace(
                formatted_address=rg.formatted_address,
                point=point,
                provider_place_id=rg.provider_place_id,
            )
        else:
            place = await resolve_place(provider, point, radius_m=args.radius)
    finally:
        await provider.aclose()
    _print_place(place, as_json=args.json)
    return 0


async def _cmd_places_add(args: argparse.Namespace) -> int:
    """Declara un lugar de referencia (casa, universidad, trabajo) con sus alias."""
    point = _parse_point(args.point) if args.point else None
    if args.point and point is None:
        _say("--point debe ser 'lat,lng' (ej. 4.65,-74.05).", err=True)
        return 2
    if point is None and not args.address:
        _say("Indicá dónde queda: --address o --point.", err=True)
        return 2
    # Con coordenadas no hace falta proveedor ni key: el dueño ya sabe dónde queda.
    provider = build_provider_from_env(provider=args.provider) if point is None else None
    try:
        with connection() as conn:
            row = await add_anchor(
                conn,
                args.user,
                name=args.name,
                address=args.address,
                point=point,
                provider=provider,
                aliases=args.alias,
            )
    except ValueError as e:
        _say(str(e), err=True)
        return 2
    finally:
        if provider is not None:
            await provider.aclose()
    if args.json:
        _say(json.dumps(row, default=str, ensure_ascii=False))
    else:
        alias = f" · alias: {', '.join(row['aliases'])}" if row["aliases"] else ""
        _say(f"{row['name']} — {row['formatted_address'] or 'sin dirección'}{alias}")
    return 0


def _cmd_places_alias(args: argparse.Namespace) -> int:
    """Suma alias a un lugar existente, referido por su nombre (nunca por id)."""
    with connection() as conn:
        found = find_places_by_name(conn, args.user, args.name)
        if not found:
            _say(f"No hay ningún lugar llamado {args.name!r} en el catálogo.", err=True)
            return 2
        if len(found) > 1:
            addrs = "; ".join(p.formatted_address or "(sin dirección)" for p in found)
            _say(
                f"Hay {len(found)} lugares llamados {args.name!r} ({addrs}); renombrá uno.",
                err=True,
            )
            return 2
        place = found[0]
        try:
            if args.remove:
                remove_aliases(conn, args.user, place.id, args.aliases)
            else:
                add_aliases(conn, args.user, place.id, args.aliases)
        except ValueError as e:
            _say(str(e), err=True)
            return 2
        aliases = list_aliases(conn, args.user, place.id)
    if args.json:
        _say(json.dumps({"name": place.name, "aliases": aliases}, ensure_ascii=False))
    else:
        _say(f"{place.name} · alias: {', '.join(aliases)}")
    return 0


def _cmd_places_coverage(args: argparse.Namespace) -> int:
    """Qué compromisos próximos tienen destino y qué textos faltan (solo DB)."""
    start: date = (
        date.fromisoformat(args.from_date) if args.from_date else datetime.now(LOCAL_TZ).date()
    )
    with connection() as conn:
        report = coverage(conn, args.user, start=start, days=args.days)
    if args.json:
        _say(json.dumps(report.to_dict(), ensure_ascii=False))
        return 0
    total = sum(report.counts.values())
    _say(
        f"\nDestinos del {report.start.isoformat()} a {args.days} días: {total} compromisos · "
        + " · ".join(f"{s}: {report.counts.get(s, 0)}" for s in STATUSES)
    )
    for r in report.rows:
        hora = r.start_time.strftime("%H:%M") if r.start_time else "--:--"
        where = f" → {r.place_name}" if r.place_name else ""
        loc = f" «{r.location}»" if r.location else ""
        _say(f"  {r.starts_on.isoformat()} {hora}  {r.status:<13} {r.title[:48]}{loc}{where}")
    if report.pendientes:
        _say(f"\n{SIN_RESOLVER.capitalize()} ({len(report.pendientes)} textos distintos):")
        for loc, n in report.pendientes:
            _say(f"  {n} veces: «{loc}»")
        _say(
            "Creá el ancla o alias que falta: memex-geo places add --name … --address … "
            '--alias "texto" | memex-geo places alias --name … "texto"'
        )
    _say("")
    return 0


def _cmd_places(args: argparse.Namespace) -> int:
    """Inventario del catálogo (solo DB, sin proveedor)."""
    sub = getattr(args, "places_cmd", None)
    if sub == "add":
        return asyncio.run(_cmd_places_add(args))
    if sub == "alias":
        return _cmd_places_alias(args)
    if sub == "coverage":
        return _cmd_places_coverage(args)
    with connection() as conn:
        items = list_places(conn, args.user, limit=args.limit)
    if args.json:
        _say(json.dumps({"items": items, "count": len(items)}, default=str, ensure_ascii=False))
        return 0
    if not items:
        _say(f"\nSin lugares en el catálogo del user {args.user} todavía.\n")
        return 0
    _say(f"\nLugares del user {args.user} ({len(items)}):")
    for p in items:
        addr = f" — {p['formatted_address']}" if p["formatted_address"] else ""
        grueso = " · grueso (ciudad/país)" if p["coarse"] else ""
        alias = f" · alias: {', '.join(p['aliases'])}" if p["aliases"] else ""
        _say(
            f"  [{p['id']}] {p['name']}{addr} ({p['lat']:.5f}, {p['lng']:.5f}) "
            f"· {p['event_count']} eventos · {p['payment_count']} pagos · {p['source']}"
            f"{grueso}{alias}"
        )
    _say("")
    return 0


def _cmd_ping(args: argparse.Namespace) -> int:
    """Inserta un ping de ubicación (emisor de prueba). Solo DB: no usa el proveedor de mapas."""
    point = _parse_point(args.point)
    if point is None:
        _say("--point debe ser 'lat,lng' (ej. 4.65,-74.05).", err=True)
        return 2
    if args.captured_at:
        try:
            captured = datetime.fromisoformat(args.captured_at)
        except ValueError:
            _say(f"--captured-at inválido: {args.captured_at!r} (usá ISO 8601 con zona).", err=True)
            return 2
        if captured.tzinfo is None:
            _say("--captured-at sin zona horaria; agregá el offset (ej. -05:00).", err=True)
            return 2
    else:
        captured = datetime.now(UTC)
    with connection() as conn:
        inserted = insert_pings(
            conn,
            user_id=args.user,
            pings=[
                PingInput(lat=point.lat, lng=point.lng, captured_at=captured, source=args.source)
            ],
        )
    _say(f"Ping guardado (user {args.user}): {point.lat}, {point.lng} · {inserted} fila(s).")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv()
    setup_logging()
    log = get_logger("memex.geo.cli")
    args = _build_parser().parse_args(argv)

    try:
        if args.cmd == "geocode":
            return asyncio.run(_cmd_geocode(args))
        if args.cmd == "trip":
            return asyncio.run(_cmd_trip(args))
        if args.cmd == "place":
            return asyncio.run(_cmd_place(args))
        if args.cmd == "places":
            return _cmd_places(args)
        if args.cmd == "ping":
            return _cmd_ping(args)
    except GeoNotFoundError as e:
        _say(f"Sin resultados para {e.query!r}.", err=True)
        return 1
    except GeoConfigError as e:
        _say(
            f"Config inválida: {e}. ¿Corriste con `doppler run -- memex-geo ...`? "
            "¿Está seteada GMAPS_API_KEY / OPENROUTE_API_KEY?",
            err=True,
        )
        return 1
    except GeoError as e:
        _say(f"Error del proveedor de mapas: {e}", err=True)
        log.warning("geo.cli.error", error=str(e))
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
