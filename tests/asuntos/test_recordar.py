"""«Cuándo recordarlo» de un asunto: API y CLI. Más suave que silenciar (sigue abierto)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from memex.db import connection
from memex.modules.asuntos.cli import main as asuntos_main
from memex.notifications import recordatorios as rec
from tests.asuntos._seed import asunto


def test_api_recordatorio(client: Any) -> None:
    a = asunto("Condonación", kind="tramite")
    r = client.put(f"/asuntos/{a}/recordatorio", json={"cada_dias": 30, "nota": "espera"})
    assert r.status_code == 200
    assert r.json()["recordatorio"]["descripcion"] == "cada 30 días"
    assert r.json()["status"] == "abierto"  # no es silenciar: sigue abierto
    assert client.get("/asuntos").json()["items"][0]["recordatorio"]["nota"] == "espera"
    assert client.get(f"/asuntos/{a}").json()["asunto"]["recordatorio"]["cada_dias"] == 30
    r = client.put(f"/asuntos/{a}/recordatorio", json={"desde": "2026-11-01"})
    assert r.json()["recordatorio"]["descripcion"] == "no antes del 01/11"
    assert client.put(f"/asuntos/{a}/recordatorio", json={}).status_code == 422
    assert client.put("/asuntos/999999/recordatorio", json={"cada_dias": 7}).status_code == 404
    r = client.delete(f"/asuntos/{a}/recordatorio")
    assert r.status_code == 200 and r.json()["recordatorio"] is None
    assert client.get(f"/asuntos/{a}").json()["asunto"]["recordatorio"] is None


def test_cli_recordar(capsys: pytest.CaptureFixture[str]) -> None:
    a = asunto("Condonación", kind="tramite")
    assert asuntos_main(["recordar", str(a), "--desde", "2026-11-01", "--cada", "30"]) == 0
    assert "cada 30 días desde el 01/11" in capsys.readouterr().out
    with connection() as c:
        pol = rec.get_policy(c, 1, "asunto", a)
    assert pol is not None and pol.desde == date(2026, 11, 1) and pol.cada_dias == 30
    assert asuntos_main(["recordar", str(a), "--desde", "mañana"]) == 2
    assert asuntos_main(["recordar", str(a)]) == 2  # ni --cada ni --desde
    assert asuntos_main(["recordar", str(a), "--normal"]) == 0
    with connection() as c:
        assert rec.get_policy(c, 1, "asunto", a) is None
    assert asuntos_main(["recordar", "999999", "--cada", "7"]) == 2
