"""Casos y corridas en la base. Los casos son mensajes reales del dueño: nunca van al repo."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.evals.checks import validate_expect

STAGES: tuple[str, ...] = ("extract", "gate", "asuntos")


@dataclass(frozen=True)
class Case:
    id: int
    name: str
    stage: str
    module_slug: str | None
    inbox_ids: tuple[int, ...]
    expect: dict[str, Any]
    note: str
    enabled: bool

    @property
    def target(self) -> str:
        """Qué se evalúa, en una palabra: el módulo, `gate` o `asuntos`."""
        return self.module_slug or self.stage


def _case(row: Any) -> Case:
    """De una fila (`RowMapping`) al caso."""
    expect = row["expect"]
    return Case(
        id=int(row["id"]),
        name=str(row["name"]),
        stage=str(row["stage"]),
        module_slug=row["module_slug"],
        inbox_ids=tuple(int(i) for i in row["inbox_ids"]),
        expect=dict(expect if isinstance(expect, dict) else json.loads(expect)),
        note=str(row["note"] or ""),
        enabled=bool(row["enabled"]),
    )


_COLS = "id, name, stage, module_slug, inbox_ids, expect, note, enabled"


def upsert_case(
    conn: Connection,
    user_id: int,
    *,
    name: str,
    stage: str,
    inbox_ids: Sequence[int],
    expect: Mapping[str, Any],
    module_slug: str | None = None,
    note: str = "",
) -> Case:
    """Crea el caso o lo reemplaza si ya existe uno con ese nombre (el nombre es la identidad:
    corregir un caso no debe dejar dos). `ValueError` si los datos no sirven."""
    name = name.strip()
    if not name:
        raise ValueError("el caso necesita un nombre")
    if stage not in STAGES:
        raise ValueError(f"etapa inválida: {stage!r}; válidas: {', '.join(STAGES)}")
    if (stage == "extract") != bool(module_slug):
        raise ValueError("`extract` exige el módulo; las otras etapas no lo llevan")
    ids = [int(i) for i in dict.fromkeys(inbox_ids)]
    if not ids:
        raise ValueError("el caso necesita al menos un mensaje")
    validate_expect(expect)
    missing = set(ids) - {
        int(r[0])
        for r in conn.execute(
            text("SELECT id FROM inbox WHERE user_id = :u AND id = ANY(:ids)"),
            {"u": user_id, "ids": ids},
        )
    }
    if missing:
        raise ValueError(f"mensajes que no existen: {sorted(missing)}")
    row = (
        conn.execute(
            text(
                f"""
                INSERT INTO eval_cases (user_id, name, stage, module_slug, inbox_ids, expect, note)
                VALUES (:u, :name, :stage, :slug, :ids, CAST(:expect AS JSONB), :note)
                ON CONFLICT (user_id, name) DO UPDATE SET
                  stage = EXCLUDED.stage, module_slug = EXCLUDED.module_slug,
                  inbox_ids = EXCLUDED.inbox_ids, expect = EXCLUDED.expect,
                  note = EXCLUDED.note, enabled = TRUE, updated_at = NOW()
                RETURNING {_COLS}
                """
            ),
            {
                "u": user_id,
                "name": name,
                "stage": stage,
                "slug": module_slug or None,
                "ids": ids,
                "expect": json.dumps(dict(expect), ensure_ascii=False),
                "note": note.strip(),
            },
        )
        .mappings()
        .one()
    )
    return _case(row)


def list_cases(
    conn: Connection,
    user_id: int,
    *,
    target: str | None = None,
    names: Sequence[str] | None = None,
    include_disabled: bool = False,
) -> list[Case]:
    """Casos del dueño, por nombre. `target` filtra por módulo o etapa (`tareas`, `gate`…)."""
    where = ["user_id = :u"]
    params: dict[str, Any] = {"u": user_id}
    if not include_disabled:
        where.append("enabled")
    if target:
        where.append("COALESCE(module_slug, stage) = :target")
        params["target"] = target
    if names:
        where.append("name = ANY(:names)")
        params["names"] = list(names)
    rows = conn.execute(
        text(f"SELECT {_COLS} FROM eval_cases WHERE {' AND '.join(where)} ORDER BY name"), params
    ).mappings()
    return [_case(r) for r in rows]


def remove_case(conn: Connection, user_id: int, name: str) -> bool:
    return (
        conn.execute(
            text("DELETE FROM eval_cases WHERE user_id = :u AND name = :n RETURNING id"),
            {"u": user_id, "n": name},
        ).first()
        is not None
    )


def start_run(conn: Connection, user_id: int, *, label: str, code_version: str) -> int:
    return int(
        conn.execute(
            text(
                "INSERT INTO eval_runs (user_id, label, code_version) VALUES (:u, :l, :v) "
                "RETURNING id"
            ),
            {"u": user_id, "l": label, "v": code_version},
        ).scalar_one()
    )


def save_result(
    conn: Connection,
    run_id: int,
    case_id: int,
    *,
    outcome: str,
    reasons: Sequence[str],
    produced: Sequence[Mapping[str, Any]],
    cost_usd: Decimal,
) -> None:
    conn.execute(
        text(
            """
            INSERT INTO eval_results (run_id, case_id, outcome, reasons, produced, cost_usd)
            VALUES (:r, :c, :o, :reasons, CAST(:produced AS JSONB), :cost)
            ON CONFLICT (run_id, case_id) DO UPDATE SET
              outcome = EXCLUDED.outcome, reasons = EXCLUDED.reasons,
              produced = EXCLUDED.produced, cost_usd = EXCLUDED.cost_usd
            """
        ),
        {
            "r": run_id,
            "c": case_id,
            "o": outcome,
            "reasons": list(reasons),
            "produced": json.dumps(list(produced), ensure_ascii=False, default=str),
            "cost": cost_usd,
        },
    )


def finish_run(conn: Connection, run_id: int) -> dict[str, Any]:
    """Cierra la corrida con sus totales (contados de los resultados guardados)."""
    row = (
        conn.execute(
            text(
                """
                UPDATE eval_runs r SET
                  finished_at = NOW(),
                  cases = t.n, passed = t.passed, failed = t.failed, errors = t.errors,
                  cost_usd = t.cost
                FROM (
                    SELECT count(*) AS n,
                           count(*) FILTER (WHERE outcome = 'pass') AS passed,
                           count(*) FILTER (WHERE outcome = 'fail') AS failed,
                           count(*) FILTER (WHERE outcome = 'error') AS errors,
                           COALESCE(sum(cost_usd), 0) AS cost
                    FROM eval_results WHERE run_id = :r
                ) t
                WHERE r.id = :r
                RETURNING r.id, r.label, r.code_version, r.started_at, r.cases, r.passed,
                          r.failed, r.errors, r.cost_usd
                """
            ),
            {"r": run_id},
        )
        .mappings()
        .one()
    )
    return dict(row)


def run_results(conn: Connection, user_id: int, run_id: int) -> list[dict[str, Any]]:
    """Resultados de una corrida con el nombre y el objetivo de cada caso."""
    rows = conn.execute(
        text(
            """
            SELECT c.name, COALESCE(c.module_slug, c.stage) AS target, c.note, e.outcome,
                   e.reasons, e.produced, e.cost_usd
            FROM eval_results e
            JOIN eval_cases c ON c.id = e.case_id
            JOIN eval_runs r ON r.id = e.run_id
            WHERE e.run_id = :r AND r.user_id = :u
            ORDER BY target, c.name
            """
        ),
        {"r": run_id, "u": user_id},
    ).mappings()
    return [dict(r) for r in rows]


def list_runs(conn: Connection, user_id: int, *, limit: int = 10) -> list[dict[str, Any]]:
    rows = conn.execute(
        text(
            "SELECT id, label, code_version, started_at, cases, passed, failed, errors, cost_usd "
            "FROM eval_runs WHERE user_id = :u AND finished_at IS NOT NULL "
            "ORDER BY id DESC LIMIT :lim"
        ),
        {"u": user_id, "lim": limit},
    ).mappings()
    return [dict(r) for r in rows]


def previous_run(conn: Connection, user_id: int, run_id: int) -> int | None:
    """La corrida terminada inmediatamente anterior a `run_id` (para comparar)."""
    prev = conn.execute(
        text(
            "SELECT max(id) FROM eval_runs WHERE user_id = :u AND id < :r "
            "AND finished_at IS NOT NULL"
        ),
        {"u": user_id, "r": run_id},
    ).scalar()
    return None if prev is None else int(prev)


def diff_runs(conn: Connection, user_id: int, before: int, after: int) -> dict[str, list[str]]:
    """Qué cambió entre dos corridas, por nombre de caso: lo que se arregló (fallaba → pasa), lo
    que se rompió (pasaba → falla) y lo que sigue fallando. Un `error` no cuenta en ningún lado:
    la llamada falló y no dice nada de la calidad."""
    rows = conn.execute(
        text(
            """
            SELECT c.name, b.outcome AS before, a.outcome AS after
            FROM eval_results a
            JOIN eval_cases c ON c.id = a.case_id AND c.user_id = :u
            JOIN eval_results b ON b.case_id = a.case_id AND b.run_id = :before
            WHERE a.run_id = :after
            ORDER BY c.name
            """
        ),
        {"u": user_id, "before": before, "after": after},
    ).mappings()
    out: dict[str, list[str]] = {"arreglado": [], "roto": [], "sigue_fallando": []}
    for r in rows:
        if r["before"] == "fail" and r["after"] == "pass":
            out["arreglado"].append(str(r["name"]))
        elif r["before"] == "pass" and r["after"] == "fail":
            out["roto"].append(str(r["name"]))
        elif r["before"] == "fail" and r["after"] == "fail":
            out["sigue_fallando"].append(str(r["name"]))
    return out
