"""memex-eval — la vara de medir: casos reales con la respuesta correcta.

  add    registra (o reemplaza) un caso
  load   registra muchos casos desde un JSON (fuera del repo: son mensajes reales del dueño)
  list   los casos, por objetivo
  run    corre los casos en seco y compara con la corrida anterior
  runs   las últimas corridas
  show   el detalle de una corrida (qué sacó el sistema en cada caso)
  diff   qué se arregló y qué se rompió entre dos corridas
  rm     borra un caso

Ejemplos:
  memex-eval add --name "acta: tareas de otros" --stage extract --module tareas \\
      --inbox 123 --expect '{"none": [{"title": "identidad visual"}]}' \\
      --note "el acta nombra a otra persona como responsable"
  memex-eval run --target tareas --label "antes del cambio de prompt"
  memex-eval run                      # todos; al final dice qué se arregló y qué se rompió
  memex-eval run --target tareas --provider deepseek --model deepseek-v4-pro   # con otro modelo

`expect` (ver `memex.evals.checks`): {"max": 0} · {"min": 1} · {"some": [{campo: regex}]} ·
{"none": [{campo: regex}]} · {"verdict": "relevant"}. El campo `*` busca en el item entero.

Correr casos llama a los modelos de verdad (cuesta): `run` muestra el costo al final.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from memex.db import connection
from memex.evals import store
from memex.evals.checks import label_of
from memex.evals.runner import DEFAULT_CONCURRENCY, run_cases
from memex.llm import aclose_llm, build_provider_client
from memex.logging import get_logger, setup_logging


def _safe(s: str) -> str:
    enc = sys.stdout.encoding or "utf-8"
    return s.encode(enc, errors="replace").decode(enc, errors="replace")


def _say(msg: str, *, err: bool = False) -> None:
    print(_safe(msg), file=sys.stderr if err else sys.stdout)


def _emit_json(obj: Any) -> None:
    print(_safe(json.dumps(obj, default=str, ensure_ascii=False)))


def _cmd_add(args: argparse.Namespace) -> int:
    with connection() as conn:
        case = store.upsert_case(
            conn,
            args.user,
            name=args.name,
            stage=args.stage,
            module_slug=args.module,
            inbox_ids=args.inbox,
            expect=json.loads(args.expect),
            note=args.note,
        )
    _say(f"caso «{case.name}» ({case.target}, {len(case.inbox_ids)} mensajes) guardado")
    return 0


def _cmd_load(args: argparse.Namespace) -> int:
    """El archivo es una lista de casos: {name, stage, module?, inbox_ids, expect, note?}. Todo o
    nada: un caso mal escrito no deja la mitad cargada."""
    raw = json.loads(Path(args.file).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("el archivo debe ser una lista de casos")
    with connection() as conn:
        for c in raw:
            store.upsert_case(
                conn,
                args.user,
                name=c["name"],
                stage=c["stage"],
                module_slug=c.get("module"),
                inbox_ids=c["inbox_ids"],
                expect=c["expect"],
                note=c.get("note", ""),
            )
    _say(f"{len(raw)} casos cargados")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    with connection() as conn:
        cases = store.list_cases(conn, args.user, target=args.target, include_disabled=True)
    if args.json:
        _emit_json([c.__dict__ for c in cases])
        return 0
    if not cases:
        _say("sin casos: registrá el primero con `memex-eval add`")
        return 0
    for c in cases:
        off = "" if c.enabled else " (apagado)"
        _say(f"[{c.target}] {c.name}{off}")
        _say(
            f"      espera {json.dumps(c.expect, ensure_ascii=False)} · mensajes {len(c.inbox_ids)}"
        )
    _say(f"\n{len(cases)} casos")
    return 0


def _cmd_rm(args: argparse.Namespace) -> int:
    with connection() as conn:
        ok = store.remove_case(conn, args.user, args.name)
    _say("borrado" if ok else "no existe un caso con ese nombre", err=not ok)
    return 0 if ok else 1


def _print_failures(results: list[dict[str, Any]], *, verbose: bool) -> None:
    for r in results:
        if r["outcome"] == "pass" and not verbose:
            continue
        marca = {"pass": "ok   ", "fail": "FALLA", "error": "ERROR"}[str(r["outcome"])]
        _say(f"  {marca} [{r['target']}] {r['name']}")
        for reason in r["reasons"]:
            _say(f"          {reason}")
        if verbose and r["produced"]:
            _say(f"          salió: {[label_of(p) for p in r['produced']]}")


def _print_summary(summary: dict[str, Any], *, verbose: bool) -> None:
    t = summary["totals"]
    _say(
        f"\ncorrida #{summary['run_id']} · versión {t['code_version']} · "
        f"{t['passed']}/{t['cases']} pasan · {t['failed']} fallan · {t['errors']} con error · "
        f"costo ${float(t['cost_usd']):.4f}"
    )
    for target, n in sorted(summary["by_target"].items()):
        total = n["pass"] + n["fail"]
        pct = f"{100 * n['pass'] // total}%" if total else "—"
        err = f" (+{n['error']} con error)" if n["error"] else ""
        _say(f"  {target:12s} {n['pass']}/{total} {pct}{err}")
    _say("")
    _print_failures(summary["results"], verbose=verbose)
    diff = summary.get("diff")
    if diff is not None:
        _say(f"\ncontra la corrida #{summary['previous_run_id']}:")
        _say(f"  arreglado ({len(diff['arreglado'])}): {diff['arreglado'] or '—'}")
        _say(f"  ROTO ({len(diff['roto'])}): {diff['roto'] or '—'}")
        _say(f"  sigue fallando: {len(diff['sigue_fallando'])}")


async def _run(args: argparse.Namespace, cases: list[store.Case]) -> dict[str, Any]:
    """Con `--provider`, todos los casos corren por ESE modelo en vez del que cada etapa tiene
    configurado (para medir cuando el de siempre está sin cuota, o para comparar modelos). Queda
    en la etiqueta: dos corridas con modelos distintos no dicen nada del código."""
    if args.provider is None:
        return await run_cases(args.user, cases, label=args.label, concurrency=args.concurrency)
    client = build_provider_client(args.provider, model=args.model)
    forced = f"{args.provider}/{args.model}" if args.model else args.provider
    label = f"{args.label} · modelo {forced}".strip(" ·")
    try:
        return await run_cases(
            args.user, cases, label=label, client=client, concurrency=args.concurrency
        )
    finally:
        await aclose_llm(client)


def _cmd_run(args: argparse.Namespace) -> int:
    if args.model and args.provider is None:
        _say("--model va con --provider", err=True)
        return 1
    with connection() as conn:
        cases = store.list_cases(conn, args.user, target=args.target, names=args.name or None)
    if not cases:
        _say("no hay casos que correr con ese filtro", err=True)
        return 1
    summary = asyncio.run(_run(args, cases))
    if args.json:
        _emit_json(summary)
    else:
        _print_summary(summary, verbose=args.verbose)
    # Código de salida para automatizar: 2 si algo que pasaba se rompió.
    diff = summary.get("diff") or {}
    return 2 if diff.get("roto") else 0


def _cmd_runs(args: argparse.Namespace) -> int:
    with connection() as conn:
        runs = store.list_runs(conn, args.user, limit=args.limit)
    if args.json:
        _emit_json(runs)
        return 0
    for r in runs:
        _say(
            f"#{r['id']} {str(r['started_at'])[:16]} v{r['code_version']} "
            f"{r['passed']}/{r['cases']} pasan, {r['errors']} con error, "
            f"${float(r['cost_usd']):.4f} {r['label']}"
        )
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    with connection() as conn:
        results = store.run_results(conn, args.user, args.run)
    if args.json:
        _emit_json(results)
        return 0
    _print_failures(results, verbose=True)
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    with connection() as conn:
        diff = store.diff_runs(conn, args.user, args.before, args.after)
    if args.json:
        _emit_json(diff)
        return 0
    for key in ("arreglado", "roto", "sigue_fallando"):
        _say(f"{key} ({len(diff[key])}):")
        for name in diff[key]:
            _say(f"  {name}")
    return 2 if diff["roto"] else 0


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="memex-eval", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--user", type=int, default=1, help="User id (default 1).")
    sub = p.add_subparsers(dest="cmd", required=True)

    add = sub.add_parser("add", help="Registra o reemplaza un caso.")
    add.add_argument("--name", required=True, help="Nombre corto y único del caso.")
    add.add_argument("--stage", required=True, choices=store.STAGES)
    add.add_argument("--module", default=None, help="Módulo (solo con --stage extract).")
    add.add_argument("--inbox", type=int, action="append", required=True, help="Repetible.")
    add.add_argument("--expect", required=True, help="JSON de lo esperado.")
    add.add_argument("--note", default="", help="El error real del que nació el caso.")

    load = sub.add_parser("load", help="Carga casos desde un JSON (todo o nada).")
    load.add_argument("--file", required=True)

    lst = sub.add_parser("list", help="Lista los casos.")
    lst.add_argument("--target", default=None, help="Módulo o etapa (tareas, gate, asuntos…).")
    lst.add_argument("--json", action="store_true")

    rm = sub.add_parser("rm", help="Borra un caso.")
    rm.add_argument("--name", required=True)

    run = sub.add_parser("run", help="Corre los casos en seco (llama a los modelos: cuesta).")
    run.add_argument("--target", default=None, help="Solo este módulo o etapa.")
    run.add_argument("--name", action="append", default=None, help="Solo este caso (repetible).")
    run.add_argument("--label", default="", help="Etiqueta de la corrida (qué se está probando).")
    run.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    run.add_argument("--provider", default=None, help="Fuerza un proveedor (deepseek, codex).")
    run.add_argument("--model", default=None, help="Modelo de ese proveedor (con --provider).")
    run.add_argument("--verbose", action="store_true", help="Muestra también los que pasan.")
    run.add_argument("--json", action="store_true")

    runs = sub.add_parser("runs", help="Las últimas corridas.")
    runs.add_argument("--limit", type=int, default=10)
    runs.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="Detalle de una corrida.")
    show.add_argument("--run", type=int, required=True)
    show.add_argument("--json", action="store_true")

    diff = sub.add_parser("diff", help="Qué cambió entre dos corridas.")
    diff.add_argument("--before", type=int, required=True)
    diff.add_argument("--after", type=int, required=True)
    diff.add_argument("--json", action="store_true")
    return p


_DISPATCH = {
    "add": _cmd_add,
    "load": _cmd_load,
    "list": _cmd_list,
    "rm": _cmd_rm,
    "run": _cmd_run,
    "runs": _cmd_runs,
    "show": _cmd_show,
    "diff": _cmd_diff,
}


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    setup_logging()
    log = get_logger("memex.evals.cli")
    args = _build_parser().parse_args(argv)
    log.info("evals.cli.start", cmd=args.cmd)
    try:
        return _DISPATCH[args.cmd](args)
    except Exception as e:
        log.exception("evals.cli.fatal", exc_type=type(e).__name__, exc_msg=str(e))
        _say(f"error: {e}", err=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
