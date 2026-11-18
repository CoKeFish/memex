"""El hilo de Gmail de cada correo: con él «Abrir en Gmail» abre la conversación y no una búsqueda.
Se lee de la respuesta de IMAP, viaja en el payload desde la ingesta y se completa para lo viejo."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import text

from memex.api.routers.inbox import gmail_url
from memex.db import connection
from memex.gmail_hilos import backfill
from memex.ingestors.imap.config import ImapConfig
from memex.ingestors.imap.gmail_ids import is_gmail, parse_thrids
from memex.ingestors.imap.source import ImapSource

HILO_DEC = 1311768467294899695
HILO_HEX = "1234567890abcdef"


def test_parse_thrids_lee_uid_e_hilo_de_cada_renglon() -> None:
    data = [
        b"12 (X-GM-THRID 1311768467294899695 UID 4321)",
        (b"13 (UID 4322 X-GM-THRID 255", b"resto"),
        b"14 (UID 4323)",  # sin hilo
        None,
    ]
    assert parse_thrids(data) == {4321: HILO_HEX, 4322: "ff"}
    assert parse_thrids([]) == {}


def test_solo_los_servidores_de_gmail() -> None:
    assert is_gmail("imap.gmail.com") and is_gmail(" IMAP.Gmail.com ")
    assert not is_gmail("imap.example.com")


def _continua(url: str) -> str:
    """A dónde sigue el selector de cuentas de Google."""
    s = urlsplit(url)
    assert (s.netloc, s.path) == ("accounts.google.com", "/AccountChooser")
    q = parse_qs(s.query)
    assert q["Email"] == ["yo@gmail.com"]
    return q["continue"][0]


def test_gmail_url_con_hilo_abre_la_conversacion() -> None:
    url = gmail_url("<abc+1@mail.test>", "yo@gmail.com", HILO_HEX)
    assert _continua(url) == f"https://mail.google.com/mail/?authuser=yo@gmail.com#all/{HILO_HEX}"


def test_gmail_url_sin_hilo_busca_por_message_id() -> None:
    url = gmail_url("<abc+1@mail.test>", "yo@gmail.com")
    assert _continua(url) == (
        "https://mail.google.com/mail/?authuser=yo@gmail.com"
        "#search/rfc822msgid%3Aabc%2B1%40mail.test"
    )
    # Sin saber de qué cuenta es, la primera del navegador.
    assert gmail_url("x@y", None) == "https://mail.google.com/mail/u/0/#search/rfc822msgid%3Ax%40y"
    assert gmail_url("x@y", None, "ff") == "https://mail.google.com/mail/u/0/#all/ff"


# ---- la ingesta ---------------------------------------------------------------------------------


class _Mensaje:
    def __init__(self, uid: int) -> None:
        m = EmailMessage()
        m["From"] = "Avisos <avisos@ejemplo.org>"
        m["To"] = "yo@gmail.com"
        m["Subject"] = f"Aviso {uid}"
        m["Message-ID"] = f"<m{uid}@ejemplo.org>"
        m["Date"] = "Tue, 17 Nov 2026 10:00:00 +0000"
        m.set_content("hola")
        self.obj = m
        self.uid = str(uid)
        self.flags: tuple[str, ...] = ()
        self.date = datetime(2026, 11, 17, 10, 0, tzinfo=UTC)
        self.size = 100


class _Cliente:
    """Un buzón de mentira: dos mensajes y, si es de Gmail, sus hilos."""

    hilos: ClassVar[dict[int, str] | Exception] = {}
    pedidos: ClassVar[list[tuple[str, list[int]]]] = []

    def __init__(self, _cfg: Any) -> None:
        pass

    def __enter__(self) -> _Cliente:
        return self

    def __exit__(self, *_a: Any) -> None:
        return None

    def folder_uidvalidity(self, _folder: str) -> int:
        return 7

    def fetch_last(self, _folder: str, *, limit: int) -> list[_Mensaje]:
        return [_Mensaje(10), _Mensaje(11)][:limit]

    def fetch_uids(self, _folder: str, uids: list[int]) -> list[_Mensaje]:
        return [_Mensaje(u) for u in uids]

    def gmail_thread_ids(self, folder: str, uids: list[int]) -> dict[int, str]:
        type(self).pedidos.append((folder, uids))
        if isinstance(self.hilos, Exception):
            raise self.hilos
        return self.hilos


def _fuente(server: str) -> ImapSource:
    return ImapSource(
        ImapConfig(
            server=server,
            port=993,
            username="yo@gmail.com",
            auth_method="basic",
            folders=["INBOX"],
            password="x",
            fetch_mode="last",
        )
    )


@pytest.fixture
def cliente(monkeypatch: pytest.MonkeyPatch) -> type[_Cliente]:
    _Cliente.hilos = {10: HILO_HEX}
    _Cliente.pedidos = []
    monkeypatch.setattr("memex.ingestors.imap.source.ImapClient", _Cliente)
    return _Cliente


def test_la_ingesta_de_gmail_trae_el_hilo_en_un_solo_pedido(cliente: type[_Cliente]) -> None:
    from memex.core.cursors import ImapCursor

    records = list(_fuente("imap.gmail.com").fetch(ImapCursor()))
    assert [r.payload["gmail_thrid"] for r in records] == [HILO_HEX, None]
    assert cliente.pedidos == [("INBOX", [10, 11])]
    # Re-traer un mensaje (reparar su payload) no le hace perder el hilo.
    uno = _fuente("imap.gmail.com").fetch_one(7, 10)
    assert uno is not None and uno.payload["gmail_thrid"] == HILO_HEX


def test_otra_cuenta_no_pregunta_por_hilos_y_un_fallo_no_tumba_la_ingesta(
    cliente: type[_Cliente],
) -> None:
    from memex.core.cursors import ImapCursor

    records = list(_fuente("imap.example.com").fetch(ImapCursor()))
    assert [r.payload["gmail_thrid"] for r in records] == [None, None]
    assert cliente.pedidos == []

    cliente.hilos = RuntimeError("el servidor no entiende X-GM-THRID")
    records = list(_fuente("imap.gmail.com").fetch(ImapCursor()))
    assert len(records) == 2 and records[0].payload["gmail_thrid"] is None


# ---- lo que ya estaba guardado ------------------------------------------------------------------


def _fuente_guardada(server: str) -> int:
    with connection() as c:
        account_id = c.execute(
            text(
                "INSERT INTO accounts (user_id, alias, provider, kind, metadata) "
                "VALUES (1, :a, 'google', 'email', CAST(:m AS jsonb)) RETURNING id"
            ),
            {"a": f"g-{uuid4().hex[:6]}", "m": json.dumps({"email": "yo@gmail.com"})},
        ).scalar_one()
        return int(
            c.execute(
                text(
                    "INSERT INTO sources (user_id, name, type, account_id, config) "
                    "VALUES (1, :n, 'imap', :a, CAST(:c AS jsonb)) RETURNING id"
                ),
                {
                    "n": f"imap-{uuid4().hex[:6]}",
                    "a": account_id,
                    "c": json.dumps({"server": server}),
                },
            ).scalar_one()
        )


def _correo(source_id: int, server: str, uidvalidity: int, uid: int) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    "VALUES (1, :s, :e, :o, CAST(:p AS jsonb)) RETURNING id"
                ),
                {
                    "s": source_id,
                    "e": f"imap:{server}:{uidvalidity}:{uid}",
                    "o": datetime(2026, 11, 17, 12, 0, tzinfo=UTC),
                    "p": json.dumps(
                        {
                            "subject": f"Aviso {uid}",
                            "folder": "INBOX",
                            "message_id": f"<m{uid}@e.org>",
                        }
                    ),
                },
            ).scalar_one()
        )


def _hilo(inbox_id: int) -> str | None:
    with connection() as c:
        valor = c.execute(
            text("SELECT payload->>'gmail_thrid' FROM inbox WHERE id = :i"), {"i": inbox_id}
        ).scalar_one()
    return None if valor is None else str(valor)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Any:
    from fastapi.testclient import TestClient

    from memex.api.app import app
    from memex.config import settings

    monkeypatch.setattr(settings, "auth_enforced", False)
    monkeypatch.setattr(settings, "api_token", "")
    return TestClient(app)


def test_backfill_completa_lo_guardado_y_el_enlace_pasa_a_abrir_el_correo(client: Any) -> None:
    gmail = _fuente_guardada("imap.gmail.com")
    otra = _fuente_guardada("imap.example.com")
    con_hilo = _correo(gmail, "imap.gmail.com", 7, 10)
    borrado = _correo(gmail, "imap.gmail.com", 7, 11)  # ya no está en la cuenta
    carpeta_vieja = _correo(gmail, "imap.gmail.com", 3, 12)  # la carpeta cambió de UIDVALIDITY
    ajeno = _correo(otra, "imap.example.com", 7, 10)

    antes = client.get(f"/inbox/origen?ids={con_hilo}").json()[0]["url_externa"]
    assert "%23search%2Frfc822msgid" in antes

    _Cliente.hilos = {10: HILO_HEX}
    _Cliente.pedidos = []
    res = backfill(1, abrir=lambda _fila: _Cliente(None))
    assert res == {"pendientes": 3, "resueltos": 1, "sin_hilo": 1, "carpeta_cambio": 1}
    assert _Cliente.pedidos == [("INBOX", [10, 11])]
    assert (_hilo(con_hilo), _hilo(borrado), _hilo(carpeta_vieja), _hilo(ajeno)) == (
        HILO_HEX,
        None,
        None,
        None,
    )

    despues = client.get(f"/inbox/origen?ids={con_hilo}").json()[0]["url_externa"]
    assert _continua(despues).endswith(f"#all/{HILO_HEX}")
    # Lo ya resuelto no se vuelve a pedir.
    assert backfill(1, abrir=lambda _fila: _Cliente(None))["resueltos"] == 0


def test_el_endpoint_completa_los_hilos(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    gmail = _fuente_guardada("imap.gmail.com")
    correo = _correo(gmail, "imap.gmail.com", 7, 10)
    _Cliente.hilos = {10: HILO_HEX}
    _Cliente.pedidos = []
    monkeypatch.setattr(
        "memex.gmail_hilos._abrir_cliente",
        lambda _user_id: lambda _fila: _Cliente(None),
    )
    r = client.post("/inbox/gmail-hilos")
    assert r.status_code == 200, r.text
    assert r.json() == {"pendientes": 1, "resueltos": 1, "sin_hilo": 0, "carpeta_cambio": 0}
    assert _hilo(correo) == HILO_HEX
