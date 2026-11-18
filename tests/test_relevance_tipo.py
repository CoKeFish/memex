"""El juez etiqueta el TIPO de cada correo (oferta | evento | otro) además del veredicto, y el
gate lo persiste (0117). Sin `tipo` o con uno inválido → `otro`."""

from __future__ import annotations

import asyncio
import json

from sqlalchemy import text

from memex.db import connection
from memex.relevance import run_relevance_gate
from memex.relevance.prompts import parse_gate_verdicts
from tests.test_relevance_gate import FakeGateLLM, _enable, _seed_msg, _seed_source


def test_parse_tipo_opcional_y_validado() -> None:
    content = json.dumps(
        {
            "verdicts": [
                {"id": 1, "verdict": "not_relevant", "tipo": "Oferta", "reason": "promo"},
                {"id": 2, "verdict": "relevant", "tipo": "cualquier cosa", "reason": "x"},
                {"id": 3, "verdict": "relevant", "reason": "sin tipo"},
            ]
        }
    )
    parsed = parse_gate_verdicts(content, {1, 2, 3, 4})
    assert parsed is not None
    assert parsed[1] == ("not_relevant", "promo", "oferta")
    assert parsed[2][2] == "otro" and parsed[3][2] == "otro"
    assert parsed[4][0] == "insufficient" and parsed[4][2] == "otro"


def test_gate_persiste_el_tipo() -> None:
    _enable("per_window")
    sid = _seed_source()
    a = _seed_msg(sid, "m1", minute=0, subject="15% de descuento")
    b = _seed_msg(sid, "m2", minute=1, subject="Charla el jueves")
    content = json.dumps(
        {
            "verdicts": [
                {"id": a, "verdict": "not_relevant", "tipo": "oferta", "reason": "promo"},
                {"id": b, "verdict": "relevant", "tipo": "evento", "reason": "charla"},
            ]
        }
    )
    asyncio.run(run_relevance_gate(1, client=FakeGateLLM(gate_content=content)))
    with connection() as c:
        rows = c.execute(
            text("SELECT inbox_id, verdict, tipo FROM relevance_verdicts ORDER BY inbox_id")
        ).all()
    assert [(int(r[0]), r[1], r[2]) for r in rows] == [
        (a, "not_relevant", "oferta"),
        (b, "relevant", "evento"),
    ]
