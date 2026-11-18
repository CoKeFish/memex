"""El canal de Telegram: lo que llega seguido entra junto, un comando no espera a nadie, y los
adjuntos de una entrada pasan a ser del gateway."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from memex.assistant.config import AssistantSettings
from memex.assistant.gateway import Incoming, Outgoing
from memex.assistant.telegram import TelegramBot, TelegramStreamer


class _Bot:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.edits: list[str] = []
        self.actions = 0

    async def send_message(self, *, chat_id: int, text: str, reply_markup: Any = None) -> Any:
        self.sent.append(text)
        return SimpleNamespace(message_id=len(self.sent))

    async def edit_message_text(
        self, *, chat_id: int, message_id: int, text: str, **_: Any
    ) -> None:
        self.edits.append(text)

    async def send_chat_action(self, *, chat_id: int, action: Any) -> None:
        self.actions += 1


class _Gateway:
    def __init__(self) -> None:
        self.seen: list[Incoming] = []

    async def handle(self, inc: Incoming, send: Any, streamer: Any = None) -> None:
        self.seen.append(inc)
        await send(Outgoing("ok"))

    async def warmup(self) -> None:
        return None


def _bot(tmp_path: Path) -> tuple[TelegramBot, _Gateway, _Bot]:
    settings = AssistantSettings(
        telegram_bot_token="x",
        media_dir=str(tmp_path),
        batch_text_wait_s=0.03,
        batch_media_wait_s=0.05,
    )
    gw = _Gateway()
    tg = TelegramBot(settings, gw)  # type: ignore[arg-type]
    bot = _Bot()
    tg._bot = bot
    return tg, gw, bot


def _update(text: str, message_id: int) -> Any:
    msg = SimpleNamespace(chat_id=5, text=text, message_id=message_id)
    return SimpleNamespace(effective_message=msg, effective_user=SimpleNamespace(id=7))


@pytest.mark.asyncio
async def test_texto_partido_entra_junto_y_un_comando_va_solo(tmp_path: Path) -> None:
    tg, gw, bot = _bot(tmp_path)
    ctx: Any = SimpleNamespace(bot=bot)
    await tg.on_text(_update("primera parte", 1), ctx)
    await tg.on_text(_update("segunda parte", 2), ctx)
    assert gw.seen == []  # todavía esperando por si llega más
    await asyncio.sleep(0.12)
    (inc,) = gw.seen
    assert inc.text == "primera parte\nsegunda parte" and inc.interruptible

    # Un comando no se junta: primero sale lo que esperaba, después él.
    await tg.on_text(_update("y otra cosa", 3), ctx)
    await tg.on_text(_update("/nuevo", 4), ctx)
    assert [i.text for i in gw.seen[1:]] == ["y otra cosa", "/nuevo"]
    assert bot.sent == ["ok", "ok", "ok"]


@pytest.mark.asyncio
async def test_el_streamer_reemplaza_lo_parcial_cuando_el_turno_se_corta() -> None:
    bot = _Bot()
    st = TelegramStreamer(bot, 5, interval_s=0.0)
    assert not await st.abort("⏩ sumado")  # nada pintado: el gateway avisa aparte
    await st.update("Leyendo las fot")
    assert await st.abort("⏩ sumado") and bot.edits[-1] == "⏩ sumado"
