"""Destinatarios y Enviados del plugin outlook-desktop.

Caso real (2026-10-20): `item.To` de Outlook trae solo los nombres visibles («Rivera Mateo;
Estudiantes DIND»), sin correo, y memex guardaba el Para vacío en todos los correos de la
universidad: no había forma de saber si un correo era para la persona o para toda la carrera.
Tampoco se leía Enviados, así que nunca se sabía si un correo ya tuvo respuesta.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from memex.core.source import SourceRecord

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN = REPO_ROOT / "plugins" / "outlook-desktop" / "__init__.py"


@pytest.fixture(scope="module")
def mod() -> ModuleType:
    spec = importlib.util.spec_from_file_location("outlook_desktop_rcpt_test", PLUGIN)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


class _Props:
    def __init__(self, props: dict[str, str]) -> None:
        self._props = props

    def GetProperty(self, tag: str) -> str:
        if tag not in self._props:
            raise KeyError(tag)
        return self._props[tag]


class _ExUser:
    def __init__(self, smtp: str) -> None:
        self.PrimarySmtpAddress = smtp


class _Entry:
    def __init__(self, kind: str, smtp: str = "", props: dict[str, str] | None = None) -> None:
        self.Type = kind
        self._smtp = smtp
        self.PropertyAccessor = _Props(props or {})

    def GetExchangeUser(self) -> _ExUser | None:
        return _ExUser(self._smtp) if self._smtp else None


class _Rcpt:
    def __init__(self, name: str, kind: int, entry: _Entry, address: str = "") -> None:
        self.Name = name
        self.Type = kind
        self.AddressEntry = entry
        self.Address = address
        self.PropertyAccessor = _Props({})


class _Recipients:
    def __init__(self, items: list[_Rcpt]) -> None:
        self._items = items
        self.Count = len(items)

    def Item(self, i: int) -> _Rcpt:
        return self._items[i - 1]


class _Item:
    def __init__(self, rcpts: list[_Rcpt], props: dict[str, str] | None = None) -> None:
        self.Recipients = _Recipients(rcpts)
        self.Class = 43
        self.EntryID = "E1"
        self.Subject = "Re: ficha de registro"
        self.Body = "Adjunto la ficha."
        self.HTMLBody = ""
        self.Size = 10
        self.SenderEmailType = "SMTP"
        self.SenderEmailAddress = "MRivera@universidad.edu.co"
        self.SenderName = "Mateo Rivera"
        self.ReceivedTime = datetime(2026, 10, 20, 9, 0)
        self.SentOn = datetime(2026, 10, 20, 9, 0)
        self.PropertyAccessor = _Props(props or {})


def _src(mod: ModuleType) -> Any:
    return mod.build_source({})


def test_para_y_cc_salen_de_recipients_con_el_correo_real(mod: ModuleType) -> None:
    exchange = _Entry("EX", smtp="mrivera@universidad.edu.co")
    smtp_prop = _Entry("SMTP", props={mod.PR_SMTP_ADDRESS: "coordinacion@universidad.edu.co"})
    item = _Item(
        [
            _Rcpt("Rivera Mateo", mod.OL_TO, exchange, address="/O=EXCHANGELABS/OU=X/CN=abc"),
            _Rcpt("Coordinación", mod.OL_CC, smtp_prop),
        ]
    )
    to, cc = mod.recipients(item, {})
    assert [a.email for a in to] == ["mrivera@universidad.edu.co"]
    assert [a.name for a in to] == ["Rivera Mateo"]
    assert [a.email for a in cc] == ["coordinacion@universidad.edu.co"]


def test_sin_recipients_usa_las_cabeceras(mod: ModuleType) -> None:
    item = _Item([])
    to, cc = mod.recipients(
        item, {"to": "Estudiantes <estudiantes@universidad.edu.co>", "cc": "a@b.co, Nadie"}
    )
    assert [a.email for a in to] == ["estudiantes@universidad.edu.co"]
    assert [a.email for a in cc] == ["a@b.co"]


def test_un_destinatario_sin_correo_no_entra(mod: ModuleType) -> None:
    item = _Item([_Rcpt("Lista sin resolver", mod.OL_TO, _Entry("EX"), address="/O=X/CN=lista")])
    to, cc = mod.recipients(item, {"to": "Lista <lista@universidad.edu.co>"})
    # Ningún destinatario resolvió → respaldo por cabeceras.
    assert [a.email for a in to] == ["lista@universidad.edu.co"]
    assert cc == []


def test_lo_enviado_es_de_la_persona_y_trae_el_hilo(mod: ModuleType) -> None:
    item = _Item(
        [_Rcpt("Casa Marina", mod.OL_TO, _Entry("SMTP", props={}), address="lisbon@hostel.com")],
        props={
            mod.PR_INTERNET_MESSAGE_ID: "<resp@universidad.edu.co>",
            mod.PR_IN_REPLY_TO_ID: "<ficha@hostel.com>",
            mod.PR_INTERNET_REFERENCES: "<a@hostel.com> <ficha@hostel.com>",
        },
    )
    rec = _src(mod)._to_record(item, "Elementos enviados", sent=True, propias=set())
    p = rec.payload
    assert p["is_self"] is True
    assert p["in_reply_to"] == "<ficha@hostel.com>"
    assert p["references"] == ["<a@hostel.com>", "<ficha@hostel.com>"]
    assert [a["email"] for a in p["to"]] == ["lisbon@hostel.com"]


def test_en_la_bandeja_es_propio_solo_si_lo_firma_una_cuenta_propia(mod: ModuleType) -> None:
    item = _Item([], props={mod.PR_INTERNET_MESSAGE_ID: "<n@x>"})
    src = _src(mod)
    propio = src._to_record(item, "Bandeja", propias={"mrivera@universidad.edu.co"})
    ajeno = src._to_record(item, "Bandeja", propias={"otra@universidad.edu.co"})
    assert propio.payload["is_self"] is True
    assert ajeno.payload["is_self"] is False


def test_cada_carpeta_avanza_su_cursor(mod: ModuleType) -> None:
    src = _src(mod)
    src.sent_folder_name = "Elementos enviados"
    cur = src.checkpoint_schema()
    t1 = datetime(2026, 10, 20, 8, tzinfo=UTC)
    t2 = datetime(2026, 10, 20, 9, tzinfo=UTC)

    def rec(folder: str, at: datetime) -> SourceRecord:
        return SourceRecord(
            external_id=f"x{at}", occurred_at=at, payload={"folder": folder}, dedupe_keys=[]
        )

    cur = src.advance_checkpoint(cur, rec("Bandeja de entrada", t2))
    cur = src.advance_checkpoint(cur, rec("Elementos enviados", t1))
    cur = src.advance_checkpoint(cur, rec("Bandeja de entrada", t1))  # más viejo: no retrocede
    assert cur.last_received_at == t2
    assert cur.last_sent_at == t1


# ---- borradores: «Responder» + guardar, nunca enviar ---- #


class _Reply:
    def __init__(self) -> None:
        self.HTMLBody = "<html><head></head><body lang=ES><p>cita</p></body></html>"
        self.EntryID = "DRAFT1"
        self.saved = 0
        self.sent = 0

    def Save(self) -> None:
        self.saved += 1

    def Send(self) -> None:
        self.sent += 1


class _Original:
    def __init__(self) -> None:
        self.reply = _Reply()

    def Reply(self) -> _Reply:
        return self.reply


class _NS:
    def __init__(self, items: dict[str, _Original]) -> None:
        self.items = items

    def GetItemFromID(self, entry_id: str) -> _Original:
        return self.items[entry_id]


def test_deliver_drafts_guarda_el_borrador_sin_enviar(
    mod: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = _Original()
    ns = _NS({"E1": original})

    class _App:
        def GetNamespace(self, _: str) -> _NS:
            return ns

    class _Win32:
        @staticmethod
        def Dispatch(_: str) -> _App:
            return _App()

    class _Pycom:
        @staticmethod
        def CoInitialize() -> None:
            pass

        @staticmethod
        def CoUninitialize() -> None:
            pass

    monkeypatch.setattr(mod, "_lazy_com", lambda: (_Pycom, _Win32))
    out = mod.deliver_drafts(
        {},
        [
            {"id": 7, "external_id": "outlook:E1", "cuerpo": "Hola <equipo>,\nva la ficha."},
            {"id": 8, "external_id": "imap:x:1:2", "cuerpo": "x"},
        ],
    )
    assert out[0] == {"id": 7, "ok": True, "ref": "DRAFT1"}
    assert out[1]["id"] == 8 and out[1]["ok"] is False
    r = original.reply
    assert (r.saved, r.sent) == (1, 0)
    # El borrador va al principio del cuerpo, escapado, antes de la cita.
    assert r.HTMLBody.index("Hola &lt;equipo&gt;,<br>va la ficha.") < r.HTMLBody.index("cita")
    assert r.HTMLBody.startswith("<html><head></head><body lang=ES><div")
