"""Adjuntos del plugin outlook-desktop: la lista siempre y los bytes de imagen/PDF/zip.

Caso real (2026-10-16): la invitación a una hackatón traía la carta formal adjunta y memex vio
solo «Adjunto encontrarás…» — Outlook no mandaba ningún adjunto, ni la lista.
"""

from __future__ import annotations

import importlib.util
import struct
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN = REPO_ROOT / "plugins" / "outlook-desktop" / "__init__.py"

_PDF = b"%PDF-1.4\n" + b"carta de invitacion " * 200


def _png(w: int, h: int) -> bytes:
    return (
        bytes([0x89])
        + b"PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", w, h)
    )


@pytest.fixture(scope="module")
def mod() -> ModuleType:
    spec = importlib.util.spec_from_file_location("outlook_desktop_attach_test", PLUGIN)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


class _Props:
    def __init__(self, props: dict[str, str]) -> None:
        self._p = props

    def GetProperty(self, tag: str) -> str:
        return self._p.get(tag, "")


class _Att:
    def __init__(self, name: str, data: bytes, mime: str = "", kind: int = 1) -> None:
        self.FileName = name
        self.Size = len(data)
        self.Type = kind
        self._data = data
        self.PropertyAccessor = _Props({mod_mime(): mime} if mime else {})

    def SaveAsFile(self, path: str) -> None:
        Path(path).write_bytes(self._data)


def mod_mime() -> str:
    return "http://schemas.microsoft.com/mapi/proptag/0x370E001F"


class _Atts:
    def __init__(self, items: list[_Att]) -> None:
        self._items = items
        self.Count = len(items)

    def Item(self, i: int) -> _Att:
        return self._items[i - 1]


class _Item:
    def __init__(self, atts: list[_Att]) -> None:
        self.Attachments = _Atts(atts)


def test_lista_siempre_y_bytes_de_lo_que_sirve(mod: ModuleType) -> None:
    item = _Item(
        [
            _Att("Carta invitacion.pdf", _PDF),  # sin mime: sale de la extensión
            _Att("pieza.png", _png(800, 600) + b"x" * 2000, mime="image/png"),
            _Att("firma.png", _png(1, 1), mime="image/png"),  # píxel: se lista, no se baja
            _Att("bases.docx", b"PK" + b"d" * 3000),  # no es media: solo la lista
            _Att("vinculo.pdf", _PDF, kind=4),  # por referencia: no hay archivo
        ]
    )
    meta, blobs = mod.attachments(item, extract=True, max_bytes=10 * 1024 * 1024)
    assert [a.filename for a in meta] == [
        "Carta invitacion.pdf",
        "pieza.png",
        "firma.png",
        "bases.docx",
        "vinculo.pdf",
    ]
    assert meta[0].content_type == "application/pdf"
    assert [(b.filename, b.content_type) for b in blobs] == [
        ("Carta invitacion.pdf", "application/pdf"),
        ("pieza.png", "image/png"),
    ]
    meta2, blobs2 = mod.attachments(item, extract=False, max_bytes=10 * 1024 * 1024)
    assert len(meta2) == 5 and blobs2 == []


def test_un_adjunto_roto_no_tumba_el_correo(mod: ModuleType) -> None:
    class _Roto(_Att):
        def SaveAsFile(self, path: str) -> None:
            raise OSError("archivo bloqueado")

    item = _Item([_Roto("a.pdf", _PDF), _Att("b.pdf", _PDF)])
    meta, blobs = mod.attachments(item, extract=True, max_bytes=10 * 1024 * 1024)
    assert len(meta) == 2 and [b.filename for b in blobs] == ["b.pdf"]


def test_sin_adjuntos(mod: ModuleType) -> None:
    class _Vacio:
        Attachments: Any = None

    assert mod.attachments(_Vacio(), extract=True, max_bytes=1) == ([], [])
