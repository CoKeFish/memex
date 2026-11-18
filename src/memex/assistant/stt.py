"""Transcripción de notas de voz (speech-to-text) detrás de un seam.

- `OpenAITranscriber`: API `/audio/transcriptions` (gpt-4o-mini-transcribe / whisper-1). Acepta
  OGG/Opus (el formato de las notas de voz de Telegram) directo. Sirve en un VPS sin GPU ni RAM
  extra; ~USD 0,003/min.
- `LocalWhisperTranscriber`: faster-whisper (extra `stt-local`), modelo `turbo` en CPU int8:
  verificado en el PC del usuario (nota de 12 s en español → transcripción exacta en 3,5 s).
  El modelo se carga una vez (lazy) y en un hilo para no bloquear el loop.
- `DisabledTranscriber`: el asistente avisa que no acepta audio.

El modelo local se carga en `warmup()` al arrancar el bot (en segundo plano): la primera vez baja
~1,6 GB a `HF_HOME` (un volumen en compose), así la primera nota de voz no espera la descarga.
Si la imagen no trae el extra `stt-local`, `warmup()` lo dice en el log al arrancar y
`memex-assistant doctor` lo marca; el bot sigue contestando texto y fotos. Eso fue exactamente lo
que pasó entre 2026-09-15 y 2026-10-16: STT=local en `.env`, imagen sin el extra → cada audio
recibía «No pude transcribir el audio: faster-whisper no está instalado» y nada quedaba en el log.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from typing import Any, Protocol

import httpx

from memex.assistant.config import AssistantSettings
from memex.logging import get_logger

_log = get_logger("memex.assistant.stt")

_MIME_BY_SUFFIX = {
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".wav": "audio/wav",
    ".webm": "audio/webm",
    ".flac": "audio/flac",
}


class SttError(RuntimeError):
    """La transcripción falló o está deshabilitada; el mensaje es apto para mostrarle al usuario."""


class Transcriber(Protocol):
    name: str

    async def transcribe(self, path: Path) -> str: ...

    async def warmup(self) -> None:
        """Dejar el motor listo (cargar/bajar el modelo). Falla con `SttError` si no va a poder."""
        ...


_LOCAL_MISSING = "faster-whisper no está instalado (uv sync --extra stt-local) o usá STT=openai"


def local_stt_problem() -> str | None:
    """Por qué `STT=local` NO va a funcionar acá, o None si el extra está instalado."""
    return None if importlib.util.find_spec("faster_whisper") else _LOCAL_MISSING


class OpenAITranscriber:
    name = "openai"

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gpt-4o-mini-transcribe",
        language: str = "es",
        base_url: str = "https://api.openai.com/v1",
        timeout_s: float = 60.0,
    ) -> None:
        if not api_key:
            raise SttError("transcripción por OpenAI sin OPENAI_API_KEY")
        self._api_key = api_key
        self._model = model
        self._language = language
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s

    async def transcribe(self, path: Path) -> str:
        mime = _MIME_BY_SUFFIX.get(path.suffix.lower(), "application/octet-stream")
        data = {"model": self._model, "language": self._language, "response_format": "json"}
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            resp = await client.post(
                f"{self._base_url}/audio/transcriptions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                data=data,
                files={"file": (path.name, path.read_bytes(), mime)},
            )
        if resp.status_code >= 400:
            _log.warning(
                "assistant.stt.openai_failed", status=resp.status_code, body=resp.text[:200]
            )
            raise SttError(f"la API de transcripción respondió {resp.status_code}")
        body: dict[str, Any] = resp.json()
        text = str(body.get("text", "")).strip()
        _log.info("assistant.stt.done", provider=self.name, chars=len(text))
        return text

    async def warmup(self) -> None:
        return None  # nada que cargar: es una API


class LocalWhisperTranscriber:
    name = "local"

    def __init__(
        self,
        *,
        model: str = "turbo",
        language: str = "es",
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self._model_name = model
        self._language = language
        self._device = device
        self._compute_type = compute_type
        self._model: Any = None
        self._lock = asyncio.Lock()

    def _load(self) -> Any:
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise SttError(_LOCAL_MISSING) from e
        return WhisperModel(self._model_name, device=self._device, compute_type=self._compute_type)

    async def _ensure_loaded(self) -> None:
        """Carga (y la primera vez descarga) el modelo; con el lock tomado por quien llama."""
        if self._model is not None:
            return
        self._model = await asyncio.to_thread(self._load)
        _log.info("assistant.stt.local_loaded", model=self._model_name, device=self._device)

    async def warmup(self) -> None:
        async with self._lock:
            await self._ensure_loaded()

    def _run(self, path: Path) -> str:
        segments, _info = self._model.transcribe(
            str(path), language=self._language, beam_size=5, vad_filter=True
        )
        return " ".join(str(s.text).strip() for s in segments).strip()

    async def transcribe(self, path: Path) -> str:
        async with self._lock:  # un modelo, una transcripción a la vez
            await self._ensure_loaded()
            text = await asyncio.to_thread(self._run, path)
        _log.info("assistant.stt.done", provider=self.name, chars=len(text))
        return text


class DisabledTranscriber:
    name = "off"

    async def transcribe(self, path: Path) -> str:
        raise SttError(
            "este asistente no tiene transcripción de audio configurada (MEMEX_ASSISTANT_STT)"
        )

    async def warmup(self) -> None:
        return None  # apagado a propósito: no es un problema que avisar


def build_transcriber(settings: AssistantSettings) -> Transcriber:
    if settings.stt == "openai":
        return OpenAITranscriber(
            settings.openai_api_key,
            model=settings.stt_openai_model,
            language=settings.stt_language,
            base_url=settings.stt_openai_base_url,
        )
    if settings.stt == "local":
        return LocalWhisperTranscriber(
            model=settings.stt_local_model,
            language=settings.stt_language,
            device=settings.stt_local_device,
            compute_type=settings.stt_local_compute_type,
        )
    return DisabledTranscriber()
