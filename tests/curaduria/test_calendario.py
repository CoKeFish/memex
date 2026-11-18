"""Curaduría de calendario con un LLM falso: UNA llamada por lote (no una por par) y las
decisiones quedan en los pares candidatos."""

from __future__ import annotations

import asyncio
import json

from sqlalchemy import text

from memex.db import connection
from memex.modules.calendar.dedup_llm import run_curaduria
from tests.calendar.test_dedup_phase2 import FakeLLM, _seed_candidate, _seed_event


def _status(a: int, b: int) -> str:
    with connection() as c:
        return str(
            c.execute(
                text(
                    "SELECT status FROM mod_calendar_dedup_candidates "
                    "WHERE event_a_id = :a AND event_b_id = :b"
                ),
                {"a": min(a, b), "b": max(a, b)},
            ).scalar_one()
        )


def test_un_lote_una_llamada_y_las_decisiones_por_par() -> None:
    a = _seed_event("Vuelo Bogotá - Madrid AS73")
    b = _seed_event("Vuelo AS0073 BOG-MAD")
    c = _seed_event("Vuelo Madrid - Lisboa ZZ4821")
    d = _seed_event("Clase de inglés")
    e = _seed_event("Clase de francés")
    for x, y in ((a, b), (b, c), (d, e)):
        _seed_candidate(x, y)
    llm = FakeLLM(
        json.dumps({"grupos": [{"ids": [a, b], "motivo": "mismo vuelo", "confianza": 0.95}]})
    )

    stats = asyncio.run(run_curaduria(1, client=llm))

    assert llm.calls == 1, "tres pares, dos racimos: una sola llamada"
    assert (stats.pairs, stats.confirmed, stats.rejected) == (3, 1, 2)
    assert (_status(a, b), _status(b, c), _status(d, e)) == ("confirmed", "rejected", "rejected")
    # idempotente: lo decidido no se vuelve a curar
    asyncio.run(run_curaduria(1, client=llm))
    assert llm.calls == 1


def test_un_grupo_sin_par_que_lo_una_agrega_el_enlace() -> None:
    a = _seed_event("Hostal Casa Marina")
    b = _seed_event("Alojamiento del congreso")
    c = _seed_event("Estadía Casa Marina Lisboa")
    _seed_candidate(a, b)
    _seed_candidate(b, c)
    llm = FakeLLM(json.dumps({"grupos": [{"ids": [a, c], "motivo": "misma estadía"}]}))
    asyncio.run(run_curaduria(1, client=llm))
    assert _status(a, c) == "confirmed"
    assert _status(a, b) == "rejected"
