"""Herramientas de SOLO LECTURA del curador: lo que puede mirar además de las fichas del lote.

    python -m memex.curaduria.ver mensaje <inbox_id>            # el correo/chat de origen
    python -m memex.curaduria.ver eventos --desde D [--hasta D] [--texto T]
    python -m memex.curaduria.ver gastos --desde D [--hasta D] [--texto T] [--monto N]

Nunca escriben: solo SELECT. Salida en texto corto (el modelo la lee).
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, timedelta

from sqlalchemy import text

from memex.db import connection

_CUERPO = 3500
_OCR = 1500
_FILAS = 60


def _limpio(s: object, n: int) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def mensaje(inbox_id: int, user_id: int = 1) -> str:
    with connection() as c:
        r = (
            c.execute(
                text(
                    """
                    SELECT i.id, s.type,
                           to_char(i.occurred_at AT TIME ZONE 'America/Bogota',
                                   'YYYY-MM-DD HH24:MI') AS t,
                           COALESCE(i.payload->'from'->>'email', i.payload->>'from', '') AS de,
                           COALESCE(i.payload->>'subject', i.payload->>'chat_name', '') AS asunto,
                           COALESCE(i.payload->>'body_text', i.payload->>'text', '') AS cuerpo
                    FROM inbox i JOIN sources s ON s.id = i.source_id
                    WHERE i.id = :i AND i.user_id = :u
                    """
                ),
                {"i": inbox_id, "u": user_id},
            )
            .mappings()
            .first()
        )
        if r is None:
            return f"mensaje {inbox_id}: no existe"
        ocr = c.execute(
            text(
                "SELECT filename, ocr_text FROM media_assets WHERE inbox_id = :i "
                "AND ocr_text IS NOT NULL ORDER BY id"
            ),
            {"i": inbox_id},
        ).all()
    out = [
        f"mensaje {r['id']} ({r['type']}) {r['t']} de {r['de']}",
        f"asunto: {_limpio(r['asunto'], 200)}",
        f"cuerpo: {_limpio(r['cuerpo'], _CUERPO)}",
    ]
    for nombre, texto_ocr in ocr:
        out.append(f"adjunto {nombre}: {_limpio(texto_ocr, _OCR)}")
    return "\n".join(out)


def eventos(desde: date, hasta: date, texto_: str = "", user_id: int = 1) -> str:
    with connection() as c:
        rows = c.execute(
            text(
                """
                SELECT e.id, e.starts_on, e.start_time, e.ends_on, e.end_time, e.title,
                       e.location, e.origin, e.source_inbox_ids, e.metadata->'hora_local' AS hl
                FROM mod_calendar_events e
                WHERE e.user_id = :u AND e.starts_on BETWEEN :d AND :h
                  AND e.provider_status IS DISTINCT FROM 'cancelled'
                  AND (:t = '' OR e.title ILIKE :p OR e.location ILIKE :p)
                ORDER BY e.starts_on, e.start_time NULLS FIRST, e.id
                LIMIT :n
                """
            ),
            {"u": user_id, "d": desde, "h": hasta, "t": texto_, "p": f"%{texto_}%", "n": _FILAS},
        ).mappings()
        return (
            "\n".join(
                f"evento {r['id']}: {r['starts_on']} {str(r['start_time'] or '')[:5]}"
                f"→{r['ends_on'] or ''} {str(r['end_time'] or '')[:5]} «{r['title']}» "
                f"@{_limpio(r['location'], 60)} "
                f"[{r['origin']}; mensajes {list(r['source_inbox_ids'])}]"
                + (f" hora del lugar {dict(r['hl'])}" if r["hl"] else "")
                for r in rows
            )
            or "sin eventos"
        )


def gastos(
    desde: date, hasta: date, texto_: str = "", monto: float | None = None, user_id: int = 1
) -> str:
    with connection() as c:
        rows = c.execute(
            text(
                """
                SELECT t.id, to_char(t.occurred_at AT TIME ZONE 'America/Bogota',
                                     'YYYY-MM-DD HH24:MI') AS t, t.occurred_at_precision AS p,
                       t.direction, t.amount, t.currency, t.status, t.kind, t.counterparty,
                       t.description, t.source_inbox_ids
                FROM mod_finance_transactions t
                WHERE t.user_id = :u
                  AND (t.occurred_at AT TIME ZONE 'America/Bogota')::date BETWEEN :d AND :h
                  AND (:t = '' OR t.counterparty ILIKE :p OR t.description ILIKE :p)
                  AND (CAST(:m AS numeric) IS NULL OR t.amount BETWEEN :m * 0.97 AND :m * 1.03)
                ORDER BY t.occurred_at, t.id
                LIMIT :n
                """
            ),
            {
                "u": user_id,
                "d": desde,
                "h": hasta,
                "t": texto_,
                "p": f"%{texto_}%",
                "m": monto,
                "n": _FILAS,
            },
        ).mappings()
        return (
            "\n".join(
                f"gasto {r['id']}: {r['t']} ({r['p']}) {r['direction']} "
                f"{r['amount']} {r['currency']} "
                f"{r['status']}/{r['kind']} «{r['counterparty']}» {_limpio(r['description'], 80)} "
                f"[mensajes {list(r['source_inbox_ids'])}]"
                for r in rows
            )
            or "sin gastos"
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="memex.curaduria.ver", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mensaje")
    m.add_argument("inbox_id", type=int)
    for nombre in ("eventos", "gastos"):
        s = sub.add_parser(nombre)
        s.add_argument("--desde", type=date.fromisoformat, required=True)
        s.add_argument("--hasta", type=date.fromisoformat)
        s.add_argument("--texto", default="")
        if nombre == "gastos":
            s.add_argument("--monto", type=float)
    a = p.parse_args(argv)
    if a.cmd == "mensaje":
        salida = mensaje(a.inbox_id)
    elif a.cmd == "eventos":
        salida = eventos(a.desde, a.hasta or a.desde + timedelta(days=1), a.texto)
    else:
        salida = gastos(a.desde, a.hasta or a.desde + timedelta(days=1), a.texto, a.monto)
    sys.stdout.write(salida + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
