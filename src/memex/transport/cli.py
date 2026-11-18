"""CLI `memex-transport` — «¿llego a tiempo?» y el plan del día.

Subcomandos:
  next-arrival — evalúa el próximo evento con lugar y reporta el veredicto (sin emitir avisos).
  plan         — los tramos del día (hoy o --date), leídos de la DB; con --recompute los
                 recalcula primero con el proveedor (gasta Maps solo si la caché venció).

Server-side: usa el proveedor de mapas (key por env var, Doppler → `doppler run -- memex-transport
...`) y la DB de memex. Exit 0 si OK; 1 si error del proveedor/config; 2 si argumentos inválidos.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from dotenv import load_dotenv

from memex.db import connection
from memex.geo.client import GeoConfigError, GeoError
from memex.geo.providers import build_provider_from_env
from memex.logging import get_logger, setup_logging
from memex.transport.config import TransportConfig
from memex.transport.job import plan_horizon
from memex.transport.plan import (
    KIND_COARSE,
    KIND_FLIGHT,
    KIND_NO_ORIGIN,
    KIND_NO_ROUTE,
    KIND_SAME_PLACE,
    ORIGIN_HOME,
    ORIGIN_PREVIOUS,
    read_plan,
)
from memex.transport.service import NextArrivalResult, assess_next_arrival

MODE_LABEL = {
    "uber": "carro",
    "transit": "transporte público",
    "a_pie": "a pie",
    "vuelo": "aeropuerto",
}


def _say(msg: str, *, err: bool = False) -> None:
    enc = sys.stdout.encoding or "utf-8"
    safe = msg.encode(enc, errors="replace").decode(enc, errors="replace")
    print(safe, file=sys.stderr if err else sys.stdout)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memex-transport")
    sub = parser.add_subparsers(dest="cmd", required=True)
    na = sub.add_parser("next-arrival", help="¿Llego a mi próximo evento? (consulta, no emite).")
    na.add_argument("--user", type=int, default=1, help="User id (default 1).")
    na.add_argument("--json", action="store_true", help="Salida JSON (última línea).")
    pl = sub.add_parser(
        "plan", help="Tramos del día: de dónde salís, cuánto tardás, a qué hora salir."
    )
    pl.add_argument("--user", type=int, default=1, help="User id (default 1).")
    pl.add_argument("--date", type=date.fromisoformat, default=None, help="Día (default hoy).")
    pl.add_argument("--days", type=int, default=1, help="Cuántos días desde --date (default 1).")
    pl.add_argument(
        "--recompute",
        action="store_true",
        help="Recalcular con el proveedor antes de mostrar (gasta Maps si la caché venció).",
    )
    pl.add_argument("--json", action="store_true", help="Salida JSON (última línea).")
    return parser


def _print_result(result: NextArrivalResult | None, *, as_json: bool) -> None:
    if result is None:
        _say(json.dumps({"upcoming": False}) if as_json else "No hay próximo evento con lugar.")
        return
    a = result.assessment
    if as_json:
        _say(
            json.dumps(
                {
                    "upcoming": True,
                    "event_id": result.event_id,
                    "title": result.title,
                    "event_start": result.event_start.isoformat(),
                    "verdict": a.verdict.value,
                    "leave_by": a.leave_by.isoformat() if a.leave_by else None,
                    "travel_seconds": a.travel_seconds,
                    "reason": result.reason,
                }
            )
        )
        return
    suffix = f" ({result.reason})" if result.reason else ""
    _say(f"Próximo: «{result.title}» a las {result.event_start:%Y-%m-%d %H:%M}")
    _say(f"Veredicto: {a.verdict.value}{suffix}")
    if a.leave_by is not None:
        _say(f"Salí a más tardar: {a.leave_by:%H:%M}")
    if a.travel_seconds is not None:
        _say(f"Viaje estimado: {a.travel_seconds // 60} min")


async def _cmd_next_arrival(args: argparse.Namespace) -> int:
    cfg = TransportConfig.from_env()
    now = datetime.now(cfg.tz)
    provider = build_provider_from_env()
    try:
        result = await assess_next_arrival(user_id=args.user, provider=provider, cfg=cfg, now=now)
    finally:
        await provider.aclose()
    _print_result(result, as_json=args.json)
    return 0


def _hhmm(iso: str | None) -> str:
    return datetime.fromisoformat(iso).strftime("%H:%M") if iso else "--:--"


def leg_line(leg: dict[str, Any]) -> str:
    """Una línea legible por tramo: hora y título, origen, modos y la salida recomendada."""
    head = f"{_hhmm(leg['event_start'])} «{leg['title']}» → {leg['dest']['name']}"
    kind = leg["kind"]
    if kind == KIND_COARSE:
        return f"{head}: ciudad/país, sin tramo"
    if kind == KIND_NO_ORIGIN:
        return f"{head}: sin origen (declará el ancla «casa»)"
    if kind == KIND_SAME_PLACE:
        return f"{head}: mismo lugar que el anterior"
    if kind == KIND_FLIGHT:
        return f"{head}: vuelo — estar en el aeropuerto a las {_hhmm(leg['leave_at'])}"
    if kind == KIND_NO_ROUTE:
        return f"{head}: sin ruta"
    origin = leg.get("origin") or {}
    if leg["origin_kind"] == ORIGIN_HOME:
        desde = "desde casa"
    elif leg["origin_kind"] == ORIGIN_PREVIOUS:
        desde = f"desde «{origin.get('title') or origin.get('name')}»"
    else:
        desde = "sin origen"
    parts: list[str] = []
    for mode, est in leg["modes"].items():
        extra = f" ({est['summary']})" if est.get("summary") else ""
        parts.append(f"{MODE_LABEL.get(mode, mode)} {est['duration_s'] // 60} min{extra}")
    if not parts:
        estado = "ya pasó" if leg["status"] == "pasado" else "sin datos del viaje"
        return f"{head}: {desde} · {estado}"
    rec = leg.get("recommended_mode")
    salir = f" · salir {_hhmm(leg['leave_at'])} ({MODE_LABEL.get(rec, rec)})" if rec else ""
    return f"{head}: {desde} · {' / '.join(parts)}{salir} · {leg['status']}"


async def _cmd_plan(args: argparse.Namespace) -> int:
    cfg = TransportConfig.from_env()
    now = datetime.now(cfg.tz)
    start: date = args.date or now.date()
    days = max(1, args.days)
    if args.recompute:
        provider = build_provider_from_env()
        try:
            _, stats = await plan_horizon(
                user_id=args.user,
                provider=provider,
                notifier=None,
                cfg=cfg,
                now=now,
                days=days,
                start=start,
            )
        finally:
            await provider.aclose()
        _say(
            f"Recalculado: {stats.days} día(s), {stats.legs} tramos, {stats.calls} llamadas a Maps."
        )
    out: list[dict[str, Any]] = []
    with connection() as conn:
        for i in range(days):
            day = date.fromordinal(start.toordinal() + i)
            out.extend(read_plan(conn, args.user, day))
    if args.json:
        _say(json.dumps({"legs": out}, ensure_ascii=False))
        return 0
    if not out:
        _say("Sin tramos: no hay compromisos con hora y lugar en ese día (o el plan no corrió).")
        return 0
    current = ""
    for leg in out:
        if leg["date"] != current:
            current = leg["date"]
            _say(f"== {current} ==")
        _say("  " + leg_line(leg))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv()
    setup_logging()
    log = get_logger("memex.transport.cli")
    args = _build_parser().parse_args(argv)
    try:
        if args.cmd == "next-arrival":
            return asyncio.run(_cmd_next_arrival(args))
        if args.cmd == "plan":
            return asyncio.run(_cmd_plan(args))
    except GeoConfigError as e:
        _say(f"Config inválida: {e}. ¿Corriste con `doppler run -- memex-transport ...`?", err=True)
        return 1
    except GeoError as e:
        _say(f"Error del proveedor de mapas: {e}", err=True)
        log.warning("transport.cli.error", error=str(e))
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
