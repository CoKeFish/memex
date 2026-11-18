"""Rellena `assistant_turns` con los turnos que ya estaban en el log (`log_events`) y marca el
origen de lo que crearon. Los turnos se guardan en su tabla desde 2026-10-19; antes solo quedaban
en el log, y diez eventos del examen de inglés aparecían «sin rastro» aunque el log decía que
los pidió una foto por Telegram.

Idempotente: un turno ya pasado (mismo chat y mismo instante) no se repite, y no pisa un origen
que ya esté puesto. Uso: `python -m memex.assistant.backfill_turnos [--user 1] [--dry-run]`.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from memex.db import connection
from memex.logging import get_logger, setup_logging

_log = get_logger("memex.assistant.backfill_turnos")

#: Lo creado por un comando aparece en el log a lo sumo así de antes de su `executed`.
_VENTANA = timedelta(seconds=60)
_TAREA_RX = re.compile(r"#(\d+)")


def _turnos(conn: Any, user_id: int, dry: bool) -> list[tuple[int, int, datetime, list[str]]]:
    """(turn_id, chat_id, ts, propuestos) de cada turno del log, insertando los que falten."""
    rows = conn.execute(
        text("SELECT ts, fields FROM log_events WHERE event = 'assistant.gateway.turn' ORDER BY ts")
    ).all()
    out: list[tuple[int, int, datetime, list[str]]] = []
    for ts, f in rows:
        chat = int(f.get("chat_id") or 0)
        propuestos = [*(f.get("auto") or []), *(f.get("proposed") or [])]
        tid = conn.execute(
            text(
                "SELECT id FROM assistant_turns WHERE user_id = :u AND chat_id = :c "
                "AND created_at = :ts"
            ),
            {"u": user_id, "c": chat, "ts": ts},
        ).scalar()
        if tid is None and not dry:
            tid = conn.execute(
                text(
                    """
                    INSERT INTO assistant_turns
                      (user_id, chat_id, canal, kind, texto, respuesta, propuestos, created_at)
                    VALUES (:u, :c, :canal, :k, :t, :r, CAST(:p AS JSONB), :ts)
                    RETURNING id
                    """
                ),
                {
                    "u": user_id,
                    "c": chat,
                    "canal": "app" if chat < 0 else "telegram",
                    "k": str(f.get("kind") or "text"),
                    "t": str(f.get("text") or ""),
                    "r": str(f.get("reply") or ""),
                    "p": json.dumps(propuestos, ensure_ascii=False),
                    "ts": ts,
                },
            ).scalar_one()
        out.append((int(tid or 0), chat, ts, propuestos))
    return out


def _turno_de(cmd: str, ts: datetime, turnos: list[tuple[int, int, datetime, list[str]]]) -> int:
    """El turno más reciente (antes del comando, hasta un día) que lo propuso. El log guardaba
    solo las primeras 4 propuestas de un turno: si no está, el último turno con propuestas de la
    hora anterior (una confirmación llega minutos después de proponer)."""
    for tid, _chat, tts, propuestos in reversed(turnos):
        if tts <= ts and ts - tts <= timedelta(days=1) and cmd in propuestos:
            return tid
    for tid, _chat, tts, propuestos in reversed(turnos):
        if tts <= ts and ts - tts <= timedelta(hours=1) and propuestos:
            return tid
    return 0


def _marcar(conn: Any, tabla: str, ident: int, origen: str, dry: bool) -> bool:
    if dry:
        return True
    return bool(
        conn.execute(
            text(
                f"UPDATE {tabla} SET metadata = metadata || jsonb_build_object('origen', "
                "CAST(:o AS TEXT)) WHERE id = :i AND NOT (metadata ? 'origen')"
            ),
            {"o": origen, "i": ident},
        ).rowcount
    )


def backfill(user_id: int = 1, *, dry: bool = False) -> dict[str, int]:
    stats = {"turnos": 0, "eventos": 0, "tareas": 0, "asuntos": 0}
    with connection() as conn:
        turnos = _turnos(conn, user_id, dry)
        stats["turnos"] = len(turnos)
        ejecutados = conn.execute(
            text(
                "SELECT ts, fields FROM log_events WHERE event = 'assistant.gateway.executed' "
                "ORDER BY ts"
            )
        ).all()
        for ts, f in ejecutados:
            cmd = str(f.get("command") or "")
            tid = _turno_de(cmd, ts, turnos)
            if not tid or int(f.get("exit_code") or 0) != 0:
                continue
            origen = f"asistente:{tid}"
            if not dry:
                conn.execute(
                    text(
                        "UPDATE assistant_turns SET ejecutados = ejecutados || CAST(:e AS JSONB) "
                        "WHERE id = :i AND NOT ejecutados @> CAST(:e AS JSONB)"
                    ),
                    {
                        "i": tid,
                        "e": json.dumps(
                            [{"cmd": cmd, "exit": 0, "out": str(f.get("output") or "")[:500]}],
                            ensure_ascii=False,
                        ),
                    },
                )
            # Lo que el comando creó: el evento o asunto que el log registró justo antes.
            if " calendario add" in cmd or " asuntos add" in cmd:
                ev, campo, tabla = (
                    ("calendar.manual.added", "event_id", "mod_calendar_events")
                    if " calendario add" in cmd
                    else ("asuntos.create", "asunto_id", "mod_asuntos")
                )
                creado = conn.execute(
                    text(
                        "SELECT fields->>:campo FROM log_events WHERE event = :ev "
                        "AND ts BETWEEN :desde AND :hasta ORDER BY ts DESC LIMIT 1"
                    ),
                    {"campo": campo, "ev": ev, "desde": ts - _VENTANA, "hasta": ts},
                ).scalar()
                if creado and _marcar(conn, tabla, int(creado), origen, dry):
                    stats["eventos" if tabla == "mod_calendar_events" else "asuntos"] += 1
            elif " tareas add" in cmd:
                m = _TAREA_RX.search(str(f.get("output") or ""))
                if m and _marcar(conn, "mod_tareas", int(m.group(1)), origen, dry):
                    stats["tareas"] += 1
    _log.info("assistant.backfill_turnos.done", user_id=user_id, dry_run=dry, **stats)
    return stats


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    p = argparse.ArgumentParser(prog="backfill_turnos", description=__doc__)
    p.add_argument("--user", type=int, default=1)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    print(json.dumps(backfill(args.user, dry=args.dry_run), ensure_ascii=False))  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
