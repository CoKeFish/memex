"""Juntar lo que llega seguido en UNA entrada, antes de dárselo al asistente.

Telegram entrega un álbum como un mensaje por foto, parte un texto largo en varios, y una persona
suele mandar «la pregunta y enseguida el pantallazo». Tratado mensaje a mensaje, ocho fotos eran
ocho turnos y ocho respuestas (2026-11-13). Acá cada chat tiene un lote abierto: lo que llega se
suma y el lote sale cuando pasa una ventana corta sin nada nuevo (más larga si trae fotos, que
tardan en subir). Mientras una foto se está descargando el lote la espera, hasta un tope.

No sabe de Telegram: recibe `Incoming` y entrega `Incoming`.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field, replace

from memex.assistant.gateway import Incoming
from memex.logging import get_logger

_log = get_logger("memex.assistant.lotes")

#: Silencio que cierra un lote de solo texto (un texto largo partido llega en décimas).
TEXT_WAIT_S = 0.8
#: Silencio que cierra un lote con fotos (un álbum sube foto a foto).
MEDIA_WAIT_S = 1.5
#: Tope de espera a una descarga lenta antes de entregar lo que haya.
MAX_WAIT_S = 8.0


@dataclass
class _Lote:
    items: list[tuple[int, Incoming]] = field(default_factory=list)
    downloading: int = 0
    opened_at: float = 0.0
    timer: asyncio.Task[None] | None = None


class Batcher:
    def __init__(
        self,
        deliver: Callable[[Incoming], Awaitable[None]],
        *,
        text_wait_s: float = TEXT_WAIT_S,
        media_wait_s: float = MEDIA_WAIT_S,
        max_wait_s: float = MAX_WAIT_S,
    ) -> None:
        self._deliver = deliver
        self._text_wait = text_wait_s
        self._media_wait = media_wait_s
        self._max_wait = max_wait_s
        self._lotes: dict[int, _Lote] = {}
        #: Entregas en curso (un turno puede durar minutos): se retienen para que no se pierdan.
        self._running: set[asyncio.Task[None]] = set()

    @contextlib.asynccontextmanager
    async def downloading(self, chat_id: int) -> AsyncIterator[None]:
        """Envuelve la descarga de un archivo: el lote del chat no sale mientras dure."""
        lote = self._lote(chat_id)
        lote.downloading += 1
        try:
            yield
        finally:
            lote.downloading -= 1

    def add(self, inc: Incoming, *, order: int = 0) -> None:
        """Suma una entrada (texto o foto) al lote de su chat y reinicia la espera. `order` es
        el orden en que el usuario la mandó (las descargas terminan desordenadas)."""
        lote = self._lote(inc.chat_id)
        lote.items.append((order, inc))
        self._arm(inc.chat_id, lote)

    async def flush(self, chat_id: int) -> None:
        """Entrega ya el lote del chat (antes de algo que no se junta: un audio, un comando)."""
        lote = self._lotes.get(chat_id)
        if lote is None:
            return
        if lote.timer is not None:
            lote.timer.cancel()
            lote.timer = None
        await self._emit(chat_id)

    def _lote(self, chat_id: int) -> _Lote:
        lote = self._lotes.get(chat_id)
        if lote is None:
            lote = _Lote(opened_at=asyncio.get_running_loop().time())
            self._lotes[chat_id] = lote
        return lote

    def _arm(self, chat_id: int, lote: _Lote) -> None:
        if lote.timer is not None:
            lote.timer.cancel()
        task = asyncio.get_running_loop().create_task(self._wait_and_emit(chat_id))
        self._running.add(task)
        task.add_done_callback(self._running.discard)
        lote.timer = task

    async def _wait_and_emit(self, chat_id: int) -> None:
        lote = self._lotes.get(chat_id)
        if lote is None:
            return
        loop = asyncio.get_running_loop()
        has_media = any(inc.images for _, inc in lote.items)
        await asyncio.sleep(self._media_wait if has_media else self._text_wait)
        # Una foto que todavía baja pertenece a este lote: se la espera, con tope.
        while lote.downloading > 0 and loop.time() - lote.opened_at < self._max_wait:
            await asyncio.sleep(0.1)
        lote.timer = None
        await self._emit(chat_id)

    async def _emit(self, chat_id: int) -> None:
        lote = self._lotes.get(chat_id)
        if lote is None or not lote.items:
            return
        items, lote.items = lote.items, []
        if lote.downloading > 0:
            # Quedó una descarga colgada: su foto abre la espera de nuevo cuando termine.
            lote.opened_at = asyncio.get_running_loop().time()
        else:
            self._lotes.pop(chat_id, None)
        merged = merge([inc for _, inc in sorted(items, key=lambda it: it[0])])
        if len(items) > 1:
            _log.info(
                "assistant.lotes.merged",
                chat_id=chat_id,
                items=len(items),
                images=len(merged.images),
            )
        try:
            await self._deliver(merged)
        except Exception:
            _log.exception("assistant.lotes.deliver_failed", chat_id=chat_id)


def merge(incs: list[Incoming]) -> Incoming:
    """Varias entradas seguidas del mismo chat → una: los textos en orden, todas las imágenes."""
    first = incs[0]
    if len(incs) == 1:
        return first
    texts = [i.text.strip() for i in incs if i.text.strip()]
    images = [img for i in incs for img in i.images]
    return replace(
        first,
        kind="photo" if images else "text",
        text="\n".join(texts),
        images=tuple(images),
    )
