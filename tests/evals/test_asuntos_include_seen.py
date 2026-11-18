"""`run_assign(dry_run, include_seen)`: medir qué diría HOY el asignador de un mensaje que ya
decidió, sin tocar lo decidido. Sin esto un caso conocido no se podía volver a evaluar: el
asignador saltea lo ya visto y la adhesión lo pegaba a sus propias llaves antes de llegar al
modelo."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.modules.asuntos.assign import run_assign
from memex.modules.asuntos.settings import AsuntosSettings
from tests.asuntos._seed import FakeLLM, asunto, msg, source


def _resp(m: int, aid: int) -> str:
    return json.dumps(
        {
            "asignaciones": [{"inbox_id": m, "asunto": f"A{aid}", "confianza": 0.9}],
            "nuevos": [],
            "actualizaciones": [
                {"asunto": f"A{aid}", "estado": "inscripción confirmada", "cerrado": False}
            ],
            "relaciones": [],
        }
    )


@pytest.mark.asyncio
async def test_include_seen_rejudges_without_writing(conn: Any) -> None:
    src = source()
    grado = asunto("Grado", kind="tramite")
    m = msg(src, subject="Citación al examen", from_addr="oficina@example.edu")
    await run_assign(1, [m], client=FakeLLM(_resp(m, grado)), settings=AsuntosSettings())
    with connection() as c:
        before = c.execute(text("SELECT count(*) FROM mod_asuntos_evidence")).scalar_one()
        seen = c.execute(text("SELECT count(*) FROM mod_asuntos_seen")).scalar_one()
    assert (before, seen) == (1, 1)

    # Sin include_seen el mensaje ya decidido ni se mira.
    skipped = await run_assign(
        1, [m], client=FakeLLM(_resp(m, grado)), settings=AsuntosSettings(), dry_run=True
    )
    assert skipped.llm_batches == 0 and skipped.proposals == []

    again = await run_assign(
        1,
        [m],
        client=FakeLLM(_resp(m, grado)),
        settings=AsuntosSettings(),
        dry_run=True,
        include_seen=True,
    )
    assert again.llm_batches == 1  # llegó al modelo: la adhesión no lo interceptó
    kinds = [p["kind"] for p in again.proposals]
    assert kinds == ["asignacion", "estado"]
    assert again.proposals[0]["asunto"].startswith(f"A{grado} ")
    assert again.proposals[1]["estado"] == "inscripción confirmada"
    with connection() as c:
        after = c.execute(text("SELECT count(*) FROM mod_asuntos_evidence")).scalar_one()
    assert after == before  # nada escrito


@pytest.mark.asyncio
async def test_include_seen_only_in_dry_run() -> None:
    with pytest.raises(ValueError, match="include_seen solo vale en dry_run"):
        await run_assign(1, [1], include_seen=True)
