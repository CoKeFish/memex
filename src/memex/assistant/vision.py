"""Leer el texto de las fotos sin codex: el OCR por visión de memex (API de OpenAI).

codex ve las imágenes directo, pero vive de una cuota de suscripción que comparte con media
tubería; cuando se agota, una foto mandada al bot quedaba esperando horas (2026-11-13). Con esto
las fotos se transcriben por API (centavos, segundos) y el turno lo resuelve el cerebro por API
sobre el texto.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path

from memex.logging import get_logger
from memex.ocr.client import OcrResult
from memex.ocr.config import OcrConfig
from memex.ocr.openai_vision import OpenAIVisionClient

_log = get_logger("memex.assistant.vision")

_CONTENT_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
#: Transcripciones que se recuerdan por archivo: un turno que se corta y vuelve a empezar con las
#: mismas fotos (llegó otra, llegó la instrucción) no las paga de nuevo.
_CACHE_MAX = 64


class OcrReader:
    """`await reader(fotos)` → la transcripción de cada una, en el mismo orden ('' si no tiene
    texto legible). Lanza `OcrError` si el proveedor falla."""

    def __init__(
        self,
        config: OcrConfig,
        *,
        client: OpenAIVisionClient | None = None,
        user_id: int = 1,
        concurrency: int = 4,
        record_cost: bool = True,
    ) -> None:
        self._config = config
        self._client = client
        self._user_id = user_id
        self._sem = asyncio.Semaphore(concurrency)
        self._record_cost = record_cost
        self._cache: OrderedDict[str, str] = OrderedDict()

    async def __call__(self, images: Sequence[Path]) -> list[str]:
        return list(await asyncio.gather(*(self._read(p) for p in images)))

    async def _read(self, path: Path) -> str:
        key = str(path)
        if key in self._cache:
            return self._cache[key]
        if self._client is None:
            self._client = OpenAIVisionClient(self._config)
        data = await asyncio.to_thread(path.read_bytes)
        content_type = _CONTENT_TYPES.get(path.suffix.lower(), "image/jpeg")
        async with self._sem:
            result = await self._client.ocr_image(image_bytes=data, content_type=content_type)
        text = result.text.strip()
        self._cache[key] = text
        while len(self._cache) > _CACHE_MAX:
            self._cache.popitem(last=False)
        if self._record_cost:
            await self._record(result)
        return text

    async def _record(self, result: OcrResult) -> None:
        try:
            from memex.core.observability import record_llm_call

            await asyncio.to_thread(
                record_llm_call,
                user_id=self._user_id,
                purpose="assistant_ocr",
                model=result.model,
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                cost_usd=result.cost_usd,
                latency_ms=result.latency_ms,
                status="ok",
                cache_hit_tokens=result.usage.cache_hit_tokens,
            )
        except Exception as e:  # la contabilidad no puede tumbar el turno
            _log.warning("assistant.vision.record_failed", error=str(e)[:200])


def transcripcion(textos: Sequence[str]) -> str:
    """Las transcripciones como bloque para el cerebro que no ve imágenes."""
    n = len(textos)
    cabeza = (
        f"[El usuario adjuntó {n} foto(s). No las estás viendo: lo que sigue es la transcripción "
        "literal del texto de cada una, hecha por un lector automático que puede equivocar "
        "alguna letra o número. Si usás teléfonos, direcciones, códigos o montos de esta "
        "transcripción en lo que propongas, decile al usuario en tu respuesta que salen de una "
        "lectura automática y conviene verificarlos contra la foto.]"
    )
    bloques = [
        f"--- Foto {i} ---\n{t or '(sin texto legible)'}" for i, t in enumerate(textos, start=1)
    ]
    return cabeza + "\n" + "\n\n".join(bloques)
