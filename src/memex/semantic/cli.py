"""memex-semantic — fichas de mensaje y vecinos (herramienta de inspección).

Comandos:
  ficha     muestra la ficha guardada de uno o más mensajes: --inbox <id> [--inbox <id> ...]
  vecinos   los k mensajes más parecidos a uno, por su ficha: --inbox <id> [--k 10]
            (--entre asuntos: busca entre los asuntos en vez de entre los mensajes)
  embed     calcula el vector de las fichas que no lo tienen con el modelo vigente [--limit N]
  backfill  pide la ficha (solo la ficha, sin re-extraer) de los mensajes relevantes que no la
            tienen: [--desde YYYY-MM-DD] [--kind email|chat|notes|all] [--limit N] [--dry-run]
            Una llamada al modelo de volumen por cada 10 mensajes (consumidor `fichas_backfill`).
  help      muestra esta ayuda

Todo lo demás es local y determinista: las fichas las escribe la extracción; `backfill` es la
única orden que llama a un modelo.
"""

from __future__ import annotations

import argparse
import sys

from dotenv import load_dotenv
from sqlalchemy import text

from memex.db import connection
from memex.logging import get_logger, setup_logging
from memex.semantic.embedder import get_ficha_embedder
from memex.semantic.fichas import SLUG_INBOX, embed_missing, read_fichas
from memex.semantic.neighbors import nearest_to


def _say(msg: str) -> None:
    enc = sys.stdout.encoding or "utf-8"
    print(msg.encode(enc, errors="replace").decode(enc, errors="replace"))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memex-semantic")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("help", help="Resumen de los comandos.")

    p = sub.add_parser("ficha", help="Ficha guardada de uno o más mensajes.")
    p.add_argument("--inbox", type=int, action="append", required=True)
    p.add_argument("--user", type=int, default=1)

    p = sub.add_parser("vecinos", help="Los k registros más parecidos a un mensaje (por ficha).")
    p.add_argument("--inbox", type=int, required=True)
    p.add_argument("--k", type=int, default=10)
    p.add_argument("--entre", default=SLUG_INBOX, help="Clase donde buscar (default: inbox).")
    p.add_argument("--user", type=int, default=1)

    p = sub.add_parser("embed", help="Vector de las fichas que no lo tienen (modelo vigente).")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--user", type=int, default=1)

    p = sub.add_parser("backfill", help="Ficha (sin re-extraer) de los mensajes que no la tienen.")
    p.add_argument("--desde", help="Fecha mínima del mensaje (YYYY-MM-DD).")
    p.add_argument("--kind", default="email", help="email | chat | notes | all (default email).")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--dry-run", action="store_true", help="Solo cuenta cuántos entrarían.")
    p.add_argument("--user", type=int, default=1)
    return parser


def _subjects(conn, ids: list[int]) -> dict[int, str]:  # type: ignore[no-untyped-def]
    if not ids:
        return {}
    rows = conn.execute(
        text(
            "SELECT id, coalesce(payload->'from'->>'name', payload->'from'->>'email', '') AS s, "
            "coalesce(payload->>'subject', left(payload->>'text', 60), '') AS a "
            "FROM inbox WHERE id = ANY(:ids)"
        ),
        {"ids": ids},
    ).all()
    return {int(r[0]): f"{str(r[1])[:24]}: {str(r[2])[:70]}" for r in rows}


def _cmd_ficha(args: argparse.Namespace) -> int:
    with connection() as conn:
        fichas = read_fichas(conn, args.user, args.inbox)
        subjects = _subjects(conn, args.inbox)
    for iid in args.inbox:
        f = fichas.get(iid)
        _say(f"mensaje #{iid} — {subjects.get(iid, '')}")
        _say(f"  {f.text()}" if f is not None else "  (sin ficha: aún no pasó por la extracción)")
    return 0


def _cmd_vecinos(args: argparse.Namespace) -> int:
    emb = get_ficha_embedder()
    if emb is None:
        _say("embeddings apagados (MEMEX_SEMANTIC_PROVIDER=off) o sin proveedor.")
        return 1
    with connection() as conn:
        near = nearest_to(
            conn,
            args.user,
            slug_from=SLUG_INBOX,
            ref_id=args.inbox,
            slug_to=args.entre,
            k=args.k,
            embedder=emb,
        )
        own = read_fichas(conn, args.user, [args.inbox]).get(args.inbox)
        labels = (
            _subjects(conn, [args.inbox, *(n.ref_id for n in near)])
            if args.entre == SLUG_INBOX
            else _subjects(conn, [args.inbox])
        )
    _say(f"mensaje #{args.inbox} — {labels.get(args.inbox, '')}")
    _say(f"  ficha: {own.text() if own else '(sin ficha)'}")
    if not near:
        _say("  sin vecinos (sin vector propio o sin registros embebidos con este modelo)")
        return 0
    _say(f"  vecinos entre «{args.entre}» (modelo {emb.model}):")
    for pos, n in enumerate(near, start=1):
        label = labels.get(n.ref_id, "") if args.entre == SLUG_INBOX else ""
        _say(f"  {pos:2d}. {n.score:.2f}  #{n.ref_id}  {label}")
    return 0


def _cmd_embed(args: argparse.Namespace) -> int:
    with connection() as conn:
        n = embed_missing(conn, args.user, limit=args.limit)
    _say(f"fichas embebidas: {n}")
    return 0


def _cmd_backfill(args: argparse.Namespace) -> int:
    import asyncio
    from datetime import date

    from memex.semantic.backfill import backfill

    kinds = () if args.kind == "all" else (args.kind,)
    since = date.fromisoformat(args.desde) if args.desde else None
    stats = asyncio.run(
        backfill(args.user, kinds=kinds, since=since, limit=args.limit, dry_run=args.dry_run)
    )
    if args.dry_run:
        _say(f"entrarían {stats.selected} mensajes (sin ficha, relevantes)")
        return 0
    _say(
        f"backfill: seleccionados={stats.selected} lotes={stats.batches} fichas={stats.fichas} "
        f"errores={stats.errors} costo=${stats.cost_usd:.4f}"
    )
    for e in stats.errors_detail[:5]:
        _say(f"  error: {e}")
    return 1 if stats.errors and not stats.fichas else 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    setup_logging()
    log = get_logger("memex.semantic.cli")
    args = _build_parser().parse_args(argv)
    if args.cmd == "help":
        _say(__doc__ or "")
        return 0
    log.info("semantic.cli.start", cmd=args.cmd)
    if args.cmd == "ficha":
        return _cmd_ficha(args)
    if args.cmd == "vecinos":
        return _cmd_vecinos(args)
    if args.cmd == "embed":
        return _cmd_embed(args)
    if args.cmd == "backfill":
        return _cmd_backfill(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
