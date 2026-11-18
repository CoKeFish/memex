"""Transcripción: la API de OpenAI con respx (sin red), el seam `build_transcriber` y `off`."""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest
import respx

from memex.assistant.config import AssistantSettings
from memex.assistant.stt import (
    DisabledTranscriber,
    LocalWhisperTranscriber,
    OpenAITranscriber,
    SttError,
    build_transcriber,
    local_stt_problem,
)


@pytest.mark.asyncio
@respx.mock
async def test_openai_transcriber_posts_multipart_and_returns_text(tmp_path: Path) -> None:
    audio = tmp_path / "nota.ogg"
    audio.write_bytes(b"OggS-fake")
    route = respx.post("https://api.openai.com/v1/audio/transcriptions").mock(
        return_value=httpx.Response(200, json={"text": "  Hola memex, pagué 25 mil de Uber. "})
    )
    stt = OpenAITranscriber("sk-test", model="gpt-4o-mini-transcribe", language="es")
    assert await stt.transcribe(audio) == "Hola memex, pagué 25 mil de Uber."
    req = route.calls[0].request
    assert req.headers["Authorization"] == "Bearer sk-test"
    body = req.content
    assert b'name="model"' in body and b"gpt-4o-mini-transcribe" in body
    assert b'name="language"' in body and b"audio/ogg" in body and b"OggS-fake" in body


@pytest.mark.asyncio
@respx.mock
async def test_openai_transcriber_error_is_stt_error(tmp_path: Path) -> None:
    audio = tmp_path / "nota.ogg"
    audio.write_bytes(b"x")
    respx.post("https://api.openai.com/v1/audio/transcriptions").mock(
        return_value=httpx.Response(429, json={"error": "rate"})
    )
    with pytest.raises(SttError, match="429"):
        await OpenAITranscriber("sk-test").transcribe(audio)


def test_build_transcriber_by_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    assert isinstance(build_transcriber(AssistantSettings(stt="openai")), OpenAITranscriber)
    assert isinstance(build_transcriber(AssistantSettings(stt="local")), LocalWhisperTranscriber)
    assert isinstance(build_transcriber(AssistantSettings(stt="off")), DisabledTranscriber)
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.delenv("OCR_API_KEY", raising=False)
    with pytest.raises(SttError, match="OPENAI_API_KEY"):
        build_transcriber(AssistantSettings(stt="openai", _env_file=None))


@pytest.mark.asyncio
async def test_disabled_transcriber_raises() -> None:
    with pytest.raises(SttError):
        await DisabledTranscriber().transcribe(Path("x.ogg"))


@pytest.mark.asyncio
async def test_warmup_is_noop_for_api_and_off() -> None:
    await DisabledTranscriber().warmup()
    await OpenAITranscriber("sk-test").warmup()


@pytest.mark.asyncio
async def test_local_without_extra_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    # Un mes entero (2026-09-15 → 10-16) el contenedor tuvo STT=local sin faster-whisper: cada
    # audio fallaba y nada lo decía. Ahora `warmup` lo dice al arrancar y `doctor` lo marca.
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # import → ImportError
    with pytest.raises(SttError, match="stt-local"):
        await LocalWhisperTranscriber().warmup()
    with pytest.raises(SttError, match="stt-local"):
        await LocalWhisperTranscriber().transcribe(Path("x.ogg"))
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)
    assert "stt-local" in (local_stt_problem() or "")
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    assert local_stt_problem() is None


def test_settings_allowlist_and_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    s = AssistantSettings(allowed_user_ids="12, 34;56", memex_command="", _env_file=None)
    assert s.allowed_ids == frozenset({12, 34, 56})
    assert s.memex_argv[-2:] == ["-m", "memex.agent_cli"]
    assert AssistantSettings(memex_command="uv run memex", _env_file=None).memex_argv == [
        "uv",
        "run",
        "memex",
    ]
