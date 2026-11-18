"""Lo que llega seguido entra al asistente como UNA entrada: un álbum, un texto partido, la
pregunta y su pantallazo. Lo que llega separado en el tiempo, por separado."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from memex.assistant.gateway import Incoming
from memex.assistant.lotes import Batcher, merge


def _batcher(**kw: float) -> tuple[Batcher, list[Incoming]]:
    out: list[Incoming] = []

    async def deliver(inc: Incoming) -> None:
        out.append(inc)

    opts = {"text_wait_s": 0.03, "media_wait_s": 0.06, "max_wait_s": 0.5} | kw
    return Batcher(deliver, **opts), out


def _foto(name: str, caption: str = "") -> Incoming:
    return Incoming(1, 7, "photo", text=caption, images=[Path(name)], interruptible=True)


def _texto(text: str, chat: int = 1) -> Incoming:
    return Incoming(chat, 7, "text", text=text, interruptible=True)


@pytest.mark.asyncio
async def test_un_album_llega_como_una_sola_entrada_en_el_orden_enviado() -> None:
    b, out = _batcher()
    # Las descargas terminan desordenadas; `order` es el orden en que se mandaron.
    b.add(_foto("c.jpg"), order=3)
    b.add(_foto("a.jpg", "las órdenes"), order=1)
    b.add(_foto("b.jpg"), order=2)
    await asyncio.sleep(0.15)
    (inc,) = out
    assert inc.kind == "photo" and inc.text == "las órdenes" and inc.interruptible
    assert [p.name for p in inc.images] == ["a.jpg", "b.jpg", "c.jpg"]


@pytest.mark.asyncio
async def test_texto_y_foto_seguidos_se_juntan_y_lo_espaciado_no() -> None:
    b, out = _batcher()
    b.add(_texto("¿qué dice acá?"), order=1)
    b.add(_foto("pantallazo.jpg"), order=2)
    await asyncio.sleep(0.15)
    b.add(_texto("otra cosa"), order=3)
    await asyncio.sleep(0.1)
    assert [(i.kind, i.text, len(i.images)) for i in out] == [
        ("photo", "¿qué dice acá?", 1),
        ("text", "otra cosa", 0),
    ]


@pytest.mark.asyncio
async def test_el_lote_espera_la_foto_que_todavia_baja() -> None:
    b, out = _batcher()
    b.add(_texto("mirá esto"), order=1)

    async def foto_lenta() -> None:
        async with b.downloading(1):
            await asyncio.sleep(0.12)  # más que la espera de texto
        b.add(_foto("lenta.jpg"), order=2)

    await asyncio.gather(foto_lenta())
    assert out == []  # el texto no salió solo: esperó la descarga
    await asyncio.sleep(0.15)
    (inc,) = out
    assert inc.text == "mirá esto" and [p.name for p in inc.images] == ["lenta.jpg"]


@pytest.mark.asyncio
async def test_una_descarga_colgada_no_retiene_el_lote_para_siempre() -> None:
    b, out = _batcher(max_wait_s=0.1)
    b.add(_texto("hola"), order=1)
    async with b.downloading(1):
        await asyncio.sleep(0.25)
        assert [i.text for i in out] == ["hola"]  # salió sin la foto, al tope


@pytest.mark.asyncio
async def test_flush_entrega_ya_y_cada_chat_tiene_su_lote() -> None:
    b, out = _batcher(text_wait_s=5.0)
    b.add(_texto("uno", chat=1), order=1)
    b.add(_texto("dos", chat=2), order=1)
    await b.flush(1)
    assert [(i.chat_id, i.text) for i in out] == [(1, "uno")]
    await b.flush(1)  # nada pendiente: no repite
    await b.flush(2)
    assert [(i.chat_id, i.text) for i in out] == [(1, "uno"), (2, "dos")]


def test_merge_de_una_sola_entrada_no_la_toca() -> None:
    solo = _texto("hola")
    assert merge([solo]) is solo
    partido = merge([_texto("primera parte"), _texto("segunda parte")])
    assert partido.kind == "text" and partido.text == "primera parte\nsegunda parte"
