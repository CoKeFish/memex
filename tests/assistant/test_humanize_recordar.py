"""El asistente describe en palabras el verbo `recordar` (cuándo recordar un asunto o tarea)."""

from __future__ import annotations

from memex.assistant.brain import WRITE_VERBS
from memex.assistant.humanize import describe


def test_recordar_es_escritura_y_se_describe() -> None:
    assert "recordar" in WRITE_VERBS
    assert describe("memex asuntos recordar 89 --cada 30") == "Recordar el asunto #89 cada 30 días"
    assert (
        describe("memex asuntos recordar 89 --desde 2026-11-01 --cada 30")
        == "Recordar el asunto #89 cada 30 días y no antes del 2026-11-01"
    )
    assert (
        describe("memex asuntos recordar 89 --normal")
        == "Recordar el asunto #89 con la cadencia normal"
    )
    assert (
        describe("memex tareas recordar --id 5 --desde 2026-11-01")
        == "Recordar la tarea #5 no antes del 2026-11-01"
    )
