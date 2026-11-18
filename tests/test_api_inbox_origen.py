"""GET /inbox/origen: de dónde salió algo, en palabras, con el enlace al correo exacto de Gmail."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote
from uuid import uuid4

import pytest
from sqlalchemy import text

from memex.api.routers.inbox import gmail_url
from memex.db import connection


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Any:
    from fastapi.testclient import TestClient

    from memex.api.app import app
    from memex.config import settings

    monkeypatch.setattr(settings, "auth_enforced", False)
    monkeypatch.setattr(settings, "api_token", "")
    return TestClient(app)


def _seed(stype: str, payload: dict[str, Any], *, email: str | None = None) -> int:
    with connection() as c:
        account_id = None
        if email:
            account_id = c.execute(
                text(
                    "INSERT INTO accounts (user_id, alias, provider, kind, metadata) "
                    "VALUES (1, :a, 'google', 'email', CAST(:m AS jsonb)) RETURNING id"
                ),
                {"a": f"g-{uuid4().hex[:6]}", "m": json.dumps({"email": email})},
            ).scalar_one()
        sid = c.execute(
            text(
                "INSERT INTO sources (user_id, name, type, account_id) "
                "VALUES (1, :n, :t, :a) RETURNING id"
            ),
            {"n": f"{stype}-{uuid4().hex[:6]}", "t": stype, "a": account_id},
        ).scalar_one()
        return int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    "VALUES (1, :s, :e, :o, CAST(:p AS jsonb)) RETURNING id"
                ),
                {
                    "s": sid,
                    "e": uuid4().hex,
                    "o": datetime(2026, 10, 19, 12, 0, tzinfo=UTC),
                    "p": json.dumps(payload),
                },
            ).scalar_one()
        )


def test_gmail_url_entra_por_el_selector_de_cuentas_con_la_cuenta_del_correo() -> None:
    # El detalle de las dos direcciones (con hilo y sin él) está en tests/test_gmail_hilos.py.
    url = gmail_url("<abc+1@mail.test>", "yo@gmail.com")
    assert url.startswith(
        "https://accounts.google.com/AccountChooser?Email=yo%40gmail.com&continue="
    )
    assert unquote(url).endswith(
        "https://mail.google.com/mail/?authuser=yo@gmail.com#search/rfc822msgid%3Aabc%2B1%40mail.test"
    )
    assert gmail_url("x@y", None).startswith("https://mail.google.com/mail/u/0/")


def test_origen_gmail_con_enlace_y_chat_sin_enlace(client: Any) -> None:
    correo = _seed(
        "imap",
        {
            "subject": "Su cita está confirmada",
            "from": {"name": "EPS", "email": "citas@eps.test"},
            "message_id": "<m1@eps.test>",
        },
        email="yo@gmail.com",
    )
    chat = _seed("telegram", {"text": "nos vemos el jueves a las 3", "sender_name": "Ana"})
    r = client.get(f"/inbox/origen?ids={correo},{chat},999999999")
    assert r.status_code == 200, r.text
    filas = {f["id"]: f for f in r.json()}
    assert set(filas) == {correo, chat}
    g = filas[correo]
    assert (g["fuente"], g["asunto"], g["remitente"]) == ("Gmail", "Su cita está confirmada", "EPS")
    assert unquote(g["url_externa"]).endswith("rfc822msgid%3Am1%40eps.test")
    t = filas[chat]
    assert (t["fuente"], t["remitente"], t["url_externa"]) == ("Telegram", "Ana", None)
    assert t["asunto"].startswith("nos vemos")
    assert client.get("/inbox/origen?ids=").json() == []


def test_origen_de_un_chat_dice_quien_y_en_que_grupo(client: Any) -> None:
    # Así llegan los mensajes de Telegram y WhatsApp: el remitente es un objeto, no un nombre.
    grupo = _seed(
        "telegram",
        {
            "text": "mañana hay reunión",
            "sender": {"display_name": "Ana", "username": "ana_demo", "is_bot": False},
            "chat_title": "Vecinos del edificio",
        },
    )
    directo = _seed(
        "telegram",
        {"text": "hola", "sender": {"display_name": "Ana", "is_self": False}, "chat_title": "Ana"},
    )
    filas = {f["id"]: f for f in client.get(f"/inbox/origen?ids={grupo},{directo}").json()}
    assert filas[grupo]["remitente"] == "Ana en Vecinos del edificio"
    assert filas[directo]["remitente"] == "Ana"
