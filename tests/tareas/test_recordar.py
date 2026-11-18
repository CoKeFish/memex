"""«Cuándo recordarla» de una tarea: API y CLI (sin política propia hereda la del asunto)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from memex.db import connection
from memex.modules.tareas.cli import main
from memex.modules.tareas.module import add
from memex.notifications import recordatorios as rec


def _tarea() -> int:
    with connection() as c:
        return int(add(c, 1, title="Resetear la autenticación de dos factores")["id"])


def test_api_recordatorio(client: Any) -> None:
    t = _tarea()
    r = client.put(f"/tareas/{t}/recordatorio", json={"desde": "2026-11-01"})
    assert r.status_code == 200
    assert r.json()["kind"] == "tarea" and r.json()["descripcion"] == "no antes del 01/11"
    assert client.put(f"/tareas/{t}/recordatorio", json={}).status_code == 422
    assert client.put("/tareas/999999/recordatorio", json={"cada_dias": 7}).status_code == 404
    assert client.delete(f"/tareas/{t}/recordatorio").status_code == 204
    assert client.delete("/tareas/999999/recordatorio").status_code == 404
    with connection() as c:
        assert rec.get_policy(c, 1, "tarea", t) is None


def test_cli_recordar(capsys: pytest.CaptureFixture[str]) -> None:
    t = _tarea()
    assert main(["recordar", "--id", str(t), "--cada", "14", "--json"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert (
        out["cada_dias"] == 14 and out["descripcion"] == "cada 14 días" and out["kind"] == "tarea"
    )
    assert main(["recordar", "--id", str(t), "--normal"]) == 0
    with connection() as c:
        assert rec.get_policy(c, 1, "tarea", t) is None
    assert main(["recordar", "--id", "999999", "--cada", "7"]) == 2
    assert main(["recordar", "--id", str(t), "--desde", "ayer"]) == 2
