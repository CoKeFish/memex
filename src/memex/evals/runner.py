"""Corre los casos EN SECO con el código de producción y guarda el resultado.

En seco = nada se escribe en los dominios (ni tareas, ni eventos, ni veredictos, ni asuntos): cada
etapa tiene su camino sin efectos —`dry_extract`, `ask_judge` tras las reglas, `run_assign(dry_run,
include_seen)`— que usa los mismos prompts, clientes y agrupamiento que la corrida real. Lo único
que deja rastro es la corrida misma (`eval_runs` / `eval_results`) y el costo de las llamadas.

Un caso termina en `pass`, `fail` o `error`. `error` es que la llamada falló (el proveedor, la
cuota, una respuesta cortada): no dice nada de la calidad, y por eso no cuenta como arreglado ni
como roto al comparar corridas.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from memex.db import connection
from memex.evals import store
from memex.evals.checks import ExpectError, evaluate
from memex.evals.store import Case
from memex.llm import LLMClient
from memex.llm.registry import aclose_llm
from memex.logging import get_logger
from memex.modules.asuntos.assign import run_assign
from memex.modules.orchestrator import _load_one_workrow, dry_extract
from memex.relevance.judge import ask_judge
from memex.relevance.providers import build_gate_client
from memex.relevance.rules import apply_active_rules
from memex.relevance.settings import get_settings as get_gate_settings
from memex.version import code_version

_log = get_logger("memex.evals.runner")

#: Casos en paralelo. Bajo a propósito: varios jueces corren por un mismo proveedor con cuota.
DEFAULT_CONCURRENCY = 3


@dataclass(frozen=True)
class CaseOutcome:
    outcome: str  # pass | fail | error
    reasons: list[str] = field(default_factory=list)
    produced: list[dict[str, Any]] = field(default_factory=list)
    cost_usd: Decimal = Decimal(0)


async def _run_extract(
    user_id: int, case: Case, client: LLMClient | None
) -> tuple[list[dict[str, Any]], Decimal, str | None]:
    assert case.module_slug is not None
    dry = await dry_extract(user_id, case.inbox_ids, case.module_slug, client=client)
    items = [i.model_dump(mode="json") for i in dry.items]
    return items, dry.cost_usd, dry.error


async def _run_gate(
    user_id: int, case: Case, client: LLMClient | None
) -> tuple[list[dict[str, Any]], Decimal, str | None]:
    """Como el gate real: primero las reglas (deterministas); lo que ninguna decide, al juez."""
    rows = [_load_one_workrow(user_id, i) for i in case.inbox_ids]
    with connection() as conn:
        settings = get_gate_settings(conn, user_id)
        application = apply_active_rules(conn, user_id, rows)
    produced: list[dict[str, Any]] = [
        {
            "inbox_id": d.inbox_id,
            "verdict": "relevant" if d.effect == "allow" else "not_relevant",
            "method": "rule",
            "reason": f"regla {d.effect}",
        }
        for d in application.decisions
    ]
    decided = {d.inbox_id for d in application.decisions}
    rest = [r for r in rows if r.inbox_id not in decided]
    if not rest:
        return produced, Decimal(0), None
    llm = client or build_gate_client(settings)
    try:
        outcome = await ask_judge(user_id, llm, rest, settings)
    finally:
        if client is None:
            await aclose_llm(llm)
    if outcome is None:
        return produced, Decimal(0), "los correos no tienen texto que juzgar"
    cost = outcome.result.cost_usd
    if outcome.verdicts is None:
        return produced, cost, outcome.error or "respuesta del juez inutilizable"
    for inbox_id, (verdict, reason) in sorted(outcome.verdicts.items()):
        produced.append(
            {
                "inbox_id": inbox_id,
                "verdict": verdict,
                "method": "llm",
                "reason": reason,
                "tipo": outcome.tipos.get(inbox_id, ""),
            }
        )
    return produced, cost, None


async def _run_asuntos(
    user_id: int, case: Case, client: LLMClient | None
) -> tuple[list[dict[str, Any]], Decimal, str | None]:
    res = await run_assign(
        user_id, list(case.inbox_ids), dry_run=True, include_seen=True, client=client
    )
    error = "el asignador falló en algún lote" if res.errors else None
    return list(res.proposals), Decimal(str(res.cost_usd)), error


_RUNNERS = {"extract": _run_extract, "gate": _run_gate, "asuntos": _run_asuntos}


async def run_case(user_id: int, case: Case, *, client: LLMClient | None = None) -> CaseOutcome:
    """Corre UN caso. Nunca lanza: lo que revienta es un `error` del caso, no de la corrida."""
    try:
        produced, cost, error = await _RUNNERS[case.stage](user_id, case, client)
    except Exception as e:
        _log.warning("evals.case.crashed", case=case.name, exc_type=type(e).__name__, exc=str(e))
        return CaseOutcome("error", [f"{type(e).__name__}: {e}"[:300]])
    if error is not None:
        return CaseOutcome("error", [error], produced, cost)
    try:
        check = evaluate(produced, case.expect)
    except ExpectError as e:
        return CaseOutcome("error", [f"caso mal escrito: {e}"], produced, cost)
    return CaseOutcome("pass" if check.passed else "fail", check.reasons, produced, cost)


async def run_cases(
    user_id: int,
    cases: Sequence[Case],
    *,
    label: str = "",
    client: LLMClient | None = None,
    concurrency: int = DEFAULT_CONCURRENCY,
) -> dict[str, Any]:
    """Corre los casos, guarda la corrida y la compara con la anterior. Devuelve el resumen:
    totales, por objetivo, los fallos con su motivo, y el diff (`arreglado` / `roto`)."""
    with connection() as conn:
        run_id = store.start_run(conn, user_id, label=label, code_version=code_version())
    sem = asyncio.Semaphore(max(1, concurrency))

    async def _one(case: Case) -> None:
        async with sem:
            out = await run_case(user_id, case, client=client)
        with connection() as conn:
            store.save_result(
                conn,
                run_id,
                case.id,
                outcome=out.outcome,
                reasons=out.reasons,
                produced=out.produced,
                cost_usd=out.cost_usd,
            )
        _log.info("evals.case.done", run_id=run_id, case=case.name, outcome=out.outcome)

    await asyncio.gather(*(_one(c) for c in cases))
    with connection() as conn:
        totals = store.finish_run(conn, run_id)
        results = store.run_results(conn, user_id, run_id)
        prev = store.previous_run(conn, user_id, run_id)
        diff = store.diff_runs(conn, user_id, prev, run_id) if prev is not None else None
    by_target: dict[str, dict[str, int]] = {}
    for r in results:
        slot = by_target.setdefault(str(r["target"]), {"pass": 0, "fail": 0, "error": 0})
        slot[str(r["outcome"])] += 1
    _log.info(
        "evals.run.done",
        run_id=run_id,
        cases=totals["cases"],
        passed=totals["passed"],
        failed=totals["failed"],
        errors=totals["errors"],
        cost_usd=str(totals["cost_usd"]),
    )
    return {
        "run_id": run_id,
        "previous_run_id": prev,
        "totals": totals,
        "by_target": by_target,
        "results": results,
        "diff": diff,
    }
