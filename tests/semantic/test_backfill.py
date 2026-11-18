"""Relleno de fichas (`memex.semantic.backfill`): pide SOLO la ficha de los mensajes relevantes
sin ficha, la guarda y la embebe; no toca nada más; lo ya hecho no se repite."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from memex.core.inbox import insert_record
from memex.core.source import SourceRecord
from memex.db import connection
from memex.llm import ChatMessage, LLMResult, LLMUsage, ResponseFormat
from memex.semantic.backfill import backfill, select_missing
from memex.semantic.embedder import FixedEmbedder, use_embedder
from memex.semantic.fichas import FICHA_ONLY_SYSTEM_PROMPT, read_fichas


def _seed(source_id: int, ext: str, *, relevant: bool, when: datetime) -> int:
    with connection() as c:
        insert_record(
            c,
            user_id=1,
            source_id=source_id,
            record=SourceRecord(
                external_id=ext,
                occurred_at=when,
                payload={"subject": f"asunto {ext}", "body_text": "texto del correo"},
                dedupe_keys=[],
            ),
        )
        iid = int(
            c.execute(
                text("SELECT id FROM inbox WHERE external_id = :e AND user_id = 1"), {"e": ext}
            ).scalar_one()
        )
        if relevant:
            c.execute(
                text(
                    "INSERT INTO relevance_verdicts (user_id, inbox_id, verdict, method) "
                    "VALUES (1, :i, 'relevant', 'rule')"
                ),
                {"i": iid},
            )
        return iid


class _FakeLLM:
    def __init__(self) -> None:
        self.calls = 0
        self.systems: list[str] = []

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
        self.systems.append(messages[0].content)
        ids = [m["id"] for m in json.loads(messages[-1].content.split("Mensajes (JSON):\n", 1)[1])]
        content = json.dumps(
            {
                "fichas": [
                    {"ids": [i], "asunto": f"Asunto {i}", "tipo": "aviso", "claves": ["x"]}
                    for i in ids
                ]
            }
        )
        return LLMResult(
            content=content,
            model="fake",
            usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            cost_usd=Decimal("0.001"),
            latency_ms=1,
            finish_reason="stop",
        )


def test_backfill_selects_relevant_without_ficha_and_saves(seed_source: dict[str, Any]) -> None:
    sid = seed_source["id"]
    a = _seed(sid, "b1", relevant=True, when=datetime(2026, 8, 1, 10, 0, tzinfo=UTC))
    b = _seed(sid, "b2", relevant=True, when=datetime(2026, 9, 1, 10, 0, tzinfo=UTC))
    _seed(sid, "b3", relevant=False, when=datetime(2026, 9, 2, 10, 0, tzinfo=UTC))
    with connection() as c:
        assert select_missing(c, 1, kinds=("email",), since=None, limit=10) == [a, b]
        assert select_missing(c, 1, kinds=("email",), since=date(2026, 8, 15), limit=10) == [b]
        assert select_missing(c, 1, kinds=("chat",), since=None, limit=10) == []
    llm = _FakeLLM()
    with use_embedder(FixedEmbedder()):
        dry = asyncio.run(backfill(1, kinds=("email",), client=llm, dry_run=True))
        assert dry.selected == 2 and llm.calls == 0
        stats = asyncio.run(backfill(1, kinds=("email",), client=llm))
    assert stats.selected == 2 and stats.batches == 1 and stats.fichas == 2 and stats.errors == 0
    assert llm.systems[0] == FICHA_ONLY_SYSTEM_PROMPT and stats.cost_usd == Decimal("0.001")
    with connection() as c:
        fichas = read_fichas(c, 1, [a, b])
        assert fichas[a].asunto == f"Asunto {a}" and fichas[b].tipo == "aviso"
        n_vec = c.execute(
            text("SELECT count(*) FROM semantic_vectors WHERE slug = 'inbox'")
        ).scalar_one()
        assert n_vec == 2
        n_calls = c.execute(
            text("SELECT count(*) FROM llm_calls WHERE purpose = 'fichas_backfill'")
        ).scalar_one()
        assert n_calls == 1
        # nada más se tocó
        assert c.execute(text("SELECT count(*) FROM module_extractions")).scalar_one() == 0
    # Segunda pasada: ya tienen ficha → nada que pedir.
    with use_embedder(FixedEmbedder()):
        again = asyncio.run(backfill(1, kinds=("email",), client=llm))
    assert again.selected == 0 and llm.calls == 1
