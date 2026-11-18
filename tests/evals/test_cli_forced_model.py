"""`memex-eval run --provider X --model Y`: los casos corren por ese modelo (no por el que cada
etapa tiene configurado) y la corrida lo dice en su etiqueta."""

from __future__ import annotations

from typing import Any

import pytest

from memex.db import connection
from memex.evals import cli, store
from tests.evals.test_runner import _enable, _finance_answer, _mail, _Scripted


def test_run_with_a_forced_model_uses_it_and_labels_the_run(
    seed_source: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable("finance")
    iid = _mail(seed_source["id"], "Factura", "factura por 40 dólares")
    with connection() as conn:
        store.upsert_case(
            conn,
            1,
            name="factura",
            stage="extract",
            module_slug="finance",
            inbox_ids=[iid],
            expect={"min": 1},
        )
    llm = _Scripted(_finance_answer(iid))
    asked: list[tuple[str, str | None]] = []

    def _fake_build(provider: str, *, model: str | None = None) -> _Scripted:
        asked.append((provider, model))
        return llm

    monkeypatch.setattr(cli, "build_provider_client", _fake_build)
    code = cli.main(["run", "--label", "prueba", "--provider", "deepseek", "--model", "grande"])
    assert code == 0 and asked == [("deepseek", "grande")] and llm.calls == 1
    with connection() as conn:
        (run,) = store.list_runs(conn, 1, limit=1)
    assert run["label"] == "prueba · modelo deepseek/grande" and run["passed"] == 1


def test_model_without_provider_is_refused(seed_source: dict[str, Any]) -> None:
    _enable("finance")
    iid = _mail(seed_source["id"], "Factura", "factura por 40 dólares")
    with connection() as conn:
        store.upsert_case(
            conn,
            1,
            name="factura",
            stage="extract",
            module_slug="finance",
            inbox_ids=[iid],
            expect={"min": 1},
        )
    assert cli.main(["run", "--model", "grande"]) == 1
    with connection() as conn:
        assert store.list_runs(conn, 1, limit=1) == []  # no arrancó ninguna corrida
