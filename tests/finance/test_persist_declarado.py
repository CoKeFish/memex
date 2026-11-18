"""Lo que el recibo declara (producto, periodo, próxima renovación) queda en el `metadata` de la
cruda, que es de donde lo leen el detector de suscripciones y la API. Y el prompt lo pide."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import text

from memex.llm import ChatMessage, LLMResult, ResponseFormat
from memex.modules.contract import ModuleContext
from memex.modules.finance.module import FinanceModule
from memex.modules.finance.prompt import FINANCE_SYSTEM_PROMPT
from memex.modules.finance.schema import TransactionItem

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection


class _NoLLM:
    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str | None = None,
        response_format: ResponseFormat = "text",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult:
        raise AssertionError("persist no debe llamar al LLM")


def _persist(conn: Connection, *items: TransactionItem) -> None:
    ctx = ModuleContext(user_id=1, conn=conn, llm=_NoLLM(), deps={}, summary_id=None, inbox_ids=())
    asyncio.run(FinanceModule().dedup(ctx, list(items)))


def test_persist_stores_what_the_receipt_declares(conn: Connection) -> None:
    _persist(
        conn,
        TransactionItem(
            source_inbox_ids=(1,),
            amount="59000",
            currency="COP",
            counterparty="Idiomas Globales Ltd.",
            occurred_on=date(2026, 10, 1),
            product="Lingua — Plan Premium",
            billing_period="monthly",
            renews_on="2026-11-01",
        ),
        TransactionItem(
            source_inbox_ids=(1,),
            amount="12000",
            currency="COP",
            counterparty="Panadería",
            occurred_on=date(2026, 10, 1),
        ),
    )
    metas = [
        r[0]
        for r in conn.execute(
            text("SELECT metadata FROM mod_finance_transactions WHERE user_id = 1 ORDER BY id")
        )
    ]
    assert metas[0] == {
        "product": "Lingua — Plan Premium",
        "billing_period": "monthly",
        "renews_on": "2026-11-01",
    }
    assert metas[1] == {}  # una compra suelta no declara nada: no se inventan claves


def test_prompt_asks_for_the_declaration_without_naming_brands() -> None:
    for campo in ("`product`", "`billing_period`", "`renews_on`"):
        assert campo in FINANCE_SYSTEM_PROMPT
    assert '"billing_period": "<weekly|biweekly|monthly|yearly|>"' in FINANCE_SYSTEM_PROMPT
    # Un contrato no trae fecha de cobro inventada.
    assert "NO inventes la fecha del primer cobro" in FINANCE_SYSTEM_PROMPT
    # A propósito NO hay regla «factura emitida = pendiente»: un servicio con débito automático
    # solo manda la factura, y volverla pendiente obligaría a marcar «ya lo pagué» cada mes. Si
    # el débito falla llega el aviso de fallo, y resolverlo no suma dos veces (`_real_payment`).
    assert "factura EMITIDA" not in FINANCE_SYSTEM_PROMPT
    # El nombre del producto es descriptivo y para un usuario final: un contrato lo trae como
    # figura en el catálogo de quien cobra (código, versión de la tarifa, precio pegados) y así
    # salía de título de la suscripción. La regla va también en la forma de la respuesta: en la
    # llamada agrupada (finanzas junto a otro módulo) solo la definición no alcanzaba.
    assert "pensado para\n  mostrárselo a un usuario final" in FINANCE_SYSTEM_PROMPT
    assert "NO son parte del nombre" in FINANCE_SYSTEM_PROMPT
    assert '"product": "<nombre descriptivo, sin códigos ni versiones|>"' in FINANCE_SYSTEM_PROMPT
