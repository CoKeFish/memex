"""Las consultas del asistente se vuelven vistas de la app, derivadas del comando que corrió."""

from __future__ import annotations

from pathlib import Path

import pytest

from memex.assistant.brain import TurnResult
from memex.assistant.gateway import Incoming
from memex.assistant.vistas import vista_de, vistas_de

from .test_gateway import FakeBrain, _collector, _gateway


def test_comandos_de_lectura_a_vistas() -> None:
    assert vista_de("memex calendario list --since 2026-10-20 --until 2026-10-21T00:00 --json") == {
        "tipo": "agenda",
        "desde": "2026-10-20",
        "hasta": "2026-10-21",
    }
    assert vista_de("uv run memex tareas list --due-before 2026-10-21 --overdue | head -5") == {
        "tipo": "tareas",
        "vencidas": True,
        "hasta": "2026-10-21",
        "asunto": None,
        "q": None,
        "estado": None,
    }
    assert vista_de("memex finance list --since=2026-10-01 --q uber")["q"] == "uber"  # type: ignore[index]
    assert vista_de("memex finance pending --days 30") == {"tipo": "pagos_pendientes"}
    assert vista_de("memex asuntos show --id 279 --json") == {"tipo": "asunto", "id": 279}
    assert vista_de("memex asuntos list --json") is None
    assert vista_de("memex tareas add --title x") is None
    assert vista_de("memex 'sin cerrar") is None


def test_sin_repetidas_sin_fallidas_y_nada_si_propone_cambios() -> None:
    cmds: list[tuple[str, int | None]] = [
        ("memex calendario list --since 2026-10-20", 0),
        ("memex calendario list --since 2026-10-20 --json", 0),
        ("memex tareas list", 1),
        ("memex asuntos show --id 3", 0),
    ]
    assert [v["tipo"] for v in vistas_de(cmds)] == ["agenda", "asunto"]
    assert vistas_de(cmds, propuso_cambios=True) == []


@pytest.mark.asyncio
async def test_gateway_manda_vistas_solo_al_canal_que_las_pide() -> None:
    res = TurnResult(
        reply="Mañana tienes dos cosas.", commands=[("memex calendario list --since 2026-10-20", 0)]
    )
    brain = FakeBrain([res, res])
    gw, _ = _gateway(brain)
    outs, send = _collector()
    await gw.handle(Incoming(1, 7, "text", text="¿qué tengo mañana?", views=True), send)
    assert outs[-1].views == [{"tipo": "agenda", "desde": "2026-10-20", "hasta": None}]
    assert "No repitas esas listas" in brain.requests[0].text
    await gw.handle(Incoming(1, 7, "voice", audio=Path("n.ogg")), send)
    assert outs[-1].views == [] and "No repitas" not in brain.requests[1].text
