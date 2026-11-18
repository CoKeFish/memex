"""La vara de medir de punta a punta con un modelo de mentira: casos en la base, corrida en seco
(no escribe en los dominios), resultado guardado y comparación entre corridas."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.evals import store
from memex.evals.runner import run_case, run_cases
from memex.llm import ChatMessage, LLMResult, LLMUsage, ResponseFormat
from memex.modules.orchestrator import dry_extract
from memex.relevance.settings import upsert_settings


class _Scripted:
    """Devuelve siempre el mismo contenido y cuenta las llamadas."""

    def __init__(self, content: str, *, finish: str = "stop") -> None:
        self.content = content
        self.finish = finish
        self.calls = 0

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str | None = None,
        response_format: ResponseFormat = "text",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult:
        self.calls += 1
        return LLMResult(
            content=self.content,
            model="fake",
            usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            cost_usd=Decimal("0.001"),
            latency_ms=1,
            finish_reason=self.finish,
        )


def _mail(source_id: int, subject: str, body: str) -> int:
    with connection() as c:
        iid = c.execute(
            text(
                "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                "VALUES (1, :s, :e, :o, CAST(:p AS JSONB)) RETURNING id"
            ),
            {
                "s": source_id,
                "e": subject,
                "o": datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
                "p": json.dumps({"subject": subject, "body_text": body}),
            },
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO classifications (user_id, inbox_id, tier) VALUES (1, :i, 'individual')"
            ),
            {"i": iid},
        )
    return int(iid)


def _enable(slug: str) -> None:
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO module_settings (user_id, module_slug, enabled) VALUES (1, :s, TRUE) "
                "ON CONFLICT (user_id, module_slug) DO UPDATE SET enabled = TRUE"
            ),
            {"s": slug},
        )


def _count(table: str) -> int:
    with connection() as c:
        return int(c.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


def _finance_answer(iid: int, *, counterparty: str = "Nubix") -> str:
    return json.dumps(
        {
            "items": [
                {
                    "source_inbox_ids": [iid],
                    "direction": "egreso",
                    "amount": 40,
                    "currency": "USD",
                    "counterparty": counterparty,
                    "evidence": "factura por 40",
                }
            ]
        }
    )


def test_dry_extract_returns_items_and_writes_nothing(seed_source: dict[str, Any]) -> None:
    _enable("finance")
    iid = _mail(seed_source["id"], "Factura", "factura por 40 dólares")
    llm = _Scripted(_finance_answer(iid))
    dry = asyncio.run(dry_extract(1, [iid], "finance", client=llm))
    assert [i.model_dump(mode="json")["counterparty"] for i in dry.items] == ["Nubix"]
    assert dry.error is None and dry.cost_usd == Decimal("0.001")
    # En seco: ni cursor, ni transacción, ni traza. Y se puede repetir.
    assert _count("module_extractions") == 0 and _count("mod_finance_transactions") == 0
    assert len(asyncio.run(dry_extract(1, [iid], "finance", client=llm)).items) == 1


def test_dry_extract_reports_a_cut_answer_as_error(seed_source: dict[str, Any]) -> None:
    _enable("finance")
    iid = _mail(seed_source["id"], "Factura", "factura por 40 dólares")
    dry = asyncio.run(dry_extract(1, [iid], "finance", client=_Scripted("{", finish="length")))
    assert dry.items == [] and dry.error is not None and "truncated" in dry.error


def test_dry_extract_rejects_an_inactive_module(seed_source: dict[str, Any]) -> None:
    iid = _mail(seed_source["id"], "x", "y")
    with pytest.raises(ValueError, match="no está activo"):
        asyncio.run(dry_extract(1, [iid], "finance", client=_Scripted("{}")))


def test_case_store_validates_and_upserts(seed_source: dict[str, Any]) -> None:
    iid = _mail(seed_source["id"], "Factura", "factura por 40")
    with connection() as c:
        case = store.upsert_case(
            c,
            1,
            name="factura",
            stage="extract",
            module_slug="finance",
            inbox_ids=[iid, iid],
            expect={"min": 1},
            note="de la auditoría",
        )
        assert case.inbox_ids == (iid,) and case.target == "finance"
        # Mismo nombre → se reemplaza, no se duplica.
        store.upsert_case(
            c,
            1,
            name="factura",
            stage="extract",
            module_slug="finance",
            inbox_ids=[iid],
            expect={"max": 0},
        )
        (only,) = store.list_cases(c, 1)
        assert only.expect == {"max": 0}
        assert store.list_cases(c, 1, target="tareas") == []

        with pytest.raises(ValueError, match="no existen"):
            store.upsert_case(c, 1, name="x", stage="gate", inbox_ids=[999_999], expect={"max": 0})
        with pytest.raises(ValueError, match="exige el módulo"):
            store.upsert_case(c, 1, name="x", stage="extract", inbox_ids=[iid], expect={"max": 0})
        with pytest.raises(ValueError, match="claves desconocidas"):
            store.upsert_case(c, 1, name="x", stage="gate", inbox_ids=[iid], expect={"nope": 1})
        assert store.remove_case(c, 1, "factura") and not store.remove_case(c, 1, "factura")


def _case(name: str, iid: int, expect: dict[str, Any]) -> store.Case:
    with connection() as c:
        return store.upsert_case(
            c, 1, name=name, stage="extract", module_slug="finance", inbox_ids=[iid], expect=expect
        )


def test_run_compares_against_the_previous_run(seed_source: dict[str, Any]) -> None:
    """Dos corridas con «modelos» distintos: la segunda arregla un caso y rompe otro, y el diff lo
    dice por nombre. Es lo que se mira antes de desplegar un cambio de prompt."""
    _enable("finance")
    iid = _mail(seed_source["id"], "Factura", "factura por 40 dólares")
    cases = [
        _case("debe salir Nubix", iid, {"some": [{"counterparty": "nubix"}]}),
        _case("no debe salir Acme", iid, {"none": [{"counterparty": "acme"}]}),
    ]

    first = asyncio.run(run_cases(1, cases, label="antes", client=_Scripted(_finance_answer(iid))))
    assert first["totals"]["passed"] == 2 and first["diff"] is None
    assert first["by_target"] == {"finance": {"pass": 2, "fail": 0, "error": 0}}

    worse = _Scripted(_finance_answer(iid, counterparty="Acme"))
    second = asyncio.run(run_cases(1, cases, label="después", client=worse))
    assert second["totals"]["failed"] == 2 and second["previous_run_id"] == first["run_id"]
    assert second["diff"]["roto"] == ["debe salir Nubix", "no debe salir Acme"]
    assert second["diff"]["arreglado"] == []
    falla = next(r for r in second["results"] if r["name"] == "no debe salir Acme")
    assert falla["outcome"] == "fail" and "Acme" in falla["reasons"][0]
    assert falla["produced"][0]["counterparty"] == "Acme"  # se guarda lo que sacó

    third = asyncio.run(run_cases(1, cases, client=_Scripted(_finance_answer(iid))))
    assert third["diff"]["arreglado"] == ["debe salir Nubix", "no debe salir Acme"]
    assert _count("mod_finance_transactions") == 0  # tres corridas, nada escrito


def test_a_failed_call_is_an_error_not_a_quality_verdict(seed_source: dict[str, Any]) -> None:
    _enable("finance")
    iid = _mail(seed_source["id"], "Factura", "factura por 40 dólares")
    case = _case("cortada", iid, {"max": 0})
    out = asyncio.run(run_case(1, case, client=_Scripted("{", finish="length")))
    assert out.outcome == "error"  # {"max": 0} «pasaría» con [] si no se distinguiera


def test_gate_case_uses_the_judge(seed_source: dict[str, Any]) -> None:
    iid = _mail(seed_source["id"], "Oferta", "50% de descuento solo hoy")
    with connection() as c:
        upsert_settings(c, 1, enabled=True)
        case = store.upsert_case(
            c, 1, name="oferta", stage="gate", inbox_ids=[iid], expect={"verdict": "not_relevant"}
        )
    answer = json.dumps(
        {
            "verdicts": [
                {"id": iid, "verdict": "not_relevant", "reason": "publicidad", "tipo": "oferta"}
            ]
        }
    )
    out = asyncio.run(run_case(1, case, client=_Scripted(answer)))
    assert out.outcome == "pass", out.reasons
    assert out.produced[0]["method"] == "llm" and out.produced[0]["tipo"] == "oferta"
    assert _count("relevance_verdicts") == 0  # en seco: el veredicto no se guarda
