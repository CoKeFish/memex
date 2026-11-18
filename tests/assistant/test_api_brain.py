"""Cerebro por API: loop de herramientas, bloqueo de escrituras en código, `proponer`, streaming
(`on_text`), tope de vueltas y el enrutador (fotos → codex, fallback ante LLMError)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import pytest

from memex.assistant.api_brain import TOOL_MEMEX, TOOL_PROPOSE, ApiBrain, RoutedBrain, plain_text
from memex.assistant.brain import TurnRequest, TurnResult
from memex.assistant.executor import ExecResult
from memex.assistant.gateway import Gateway, Incoming, Outgoing
from memex.assistant.session import SessionStore
from memex.llm.client import LLMError, LLMUsage
from memex.llm.tools import (
    AgentMessage,
    StreamDone,
    StreamEvent,
    TextDelta,
    ToolCall,
    ToolCallsEvent,
    ToolSpec,
)


def _done(text: str = "", calls: tuple[ToolCall, ...] = ()) -> StreamDone:
    return StreamDone(
        model="m",
        usage=LLMUsage(10, 5, 15),
        cost_usd=Decimal("0.001"),
        latency_ms=5,
        finish_reason="tool_calls" if calls else "stop",
        text=text,
        tool_calls=calls,
    )


def _calls(*pairs: tuple[str, dict[str, object]]) -> tuple[ToolCall, ...]:
    return tuple(ToolCall(f"c{i}", name, args) for i, (name, args) in enumerate(pairs))


class FakeToolClient:
    def __init__(self, rounds: list[list[StreamEvent]]) -> None:
        self.rounds = list(rounds)
        self.seen: list[list[AgentMessage]] = []

    def stream_tools(
        self,
        messages: Sequence[AgentMessage],
        *,
        tools: Sequence[ToolSpec] = (),
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[StreamEvent]:
        self.seen.append(list(messages))
        events = self.rounds.pop(0) if self.rounds else [_done("")]

        async def gen() -> AsyncIterator[StreamEvent]:
            for ev in events:
                yield ev

        return gen()


@dataclass
class FakeExecutor:
    output: str = '{"items": []}'
    ran: list[str] = field(default_factory=list)

    async def run(self, command: str) -> ExecResult:
        self.ran.append(command)
        return ExecResult(command, 0, self.output)


def _brain(client: FakeToolClient, executor: FakeExecutor, **kw: object) -> ApiBrain:
    return ApiBrain(
        client=client,
        help_text="DOC",
        executor=executor,
        model="m",
        record_cost=False,
        **kw,  # type: ignore[arg-type]
    )


@pytest.mark.asyncio
async def test_text_only_turn_streams_accumulated_text() -> None:
    client = FakeToolClient([[TextDelta("Ho"), TextDelta("la"), _done("Hola")]])
    seen: list[str] = []

    async def on_text(t: str) -> None:
        seen.append(t)

    res = await _brain(client, FakeExecutor()).run(
        TurnRequest(
            text="hola", history=[("usuario", "antes"), ("asistente", "ok")], on_text=on_text
        )
    )
    assert res.reply == "Hola" and res.commands == [] and res.proposed_commands == []
    assert seen == ["Ho", "Hola"] and res.tokens == 15
    msgs = client.seen[0]
    assert msgs[0].role == "system" and "DOC" in msgs[0].content
    assert [(m.role, m.content) for m in msgs[1:]] == [
        ("user", "antes"),
        ("assistant", "ok"),
        ("user", "hola"),
    ]


@pytest.mark.asyncio
async def test_tool_round_then_answer() -> None:
    calls = _calls((TOOL_MEMEX, {"command": "tareas list --json"}))
    client = FakeToolClient(
        [
            [ToolCallsEvent(calls), _done(calls=calls)],
            [TextDelta("No tenés tareas."), _done("No tenés tareas.")],
        ]
    )
    ex = FakeExecutor()
    res = await _brain(client, ex).run(TurnRequest(text="¿qué tareas tengo?"))
    assert ex.ran == ["memex tareas list --json"]
    assert res.commands == [("memex tareas list --json", 0)]
    assert res.reply == "No tenés tareas."
    second = client.seen[1]
    assert second[-2].role == "assistant" and second[-2].tool_calls == calls
    assert second[-1].role == "tool" and second[-1].tool_call_id == "c0"
    assert second[-1].content == '{"items": []}'


@pytest.mark.asyncio
async def test_write_via_memex_is_rejected_in_code() -> None:
    calls = _calls((TOOL_MEMEX, {"command": "memex tareas add --title x"}))
    client = FakeToolClient([[ToolCallsEvent(calls), _done(calls=calls)], [_done("ok")]])
    ex = FakeExecutor()
    res = await _brain(client, ex).run(TurnRequest(text="agregá x"))
    assert ex.ran == []  # nunca llegó al ejecutor
    tool_msg = client.seen[1][-1]
    assert tool_msg.content.startswith("RECHAZADO") and TOOL_PROPOSE in tool_msg.content
    assert res.commands == [("memex tareas add --title x", None)]
    assert res.unconfirmed_writes == []


@pytest.mark.asyncio
async def test_propose_registers_valid_commands_only() -> None:
    calls = _calls(
        (
            TOOL_PROPOSE,
            {
                "commands": [
                    "memex tareas add --title x",
                    "rm -rf / && memex",
                    "uv run memex finance register --amount 5",
                ]
            },
        )
    )
    client = FakeToolClient(
        [[ToolCallsEvent(calls), _done(calls=calls)], [TextDelta("Listo."), _done("Listo.")]]
    )
    res = await _brain(client, FakeExecutor()).run(TurnRequest(text="agregá"))
    assert res.proposed_commands == [
        "memex tareas add --title x",
        "memex finance register --amount 5",
    ]
    assert "Rechazados" in client.seen[1][-1].content
    assert res.reply == "Listo."


@pytest.mark.asyncio
async def test_max_tool_rounds_exhausted() -> None:
    calls = _calls((TOOL_MEMEX, {"command": "tareas list --json"}))
    client = FakeToolClient([[ToolCallsEvent(calls), _done(calls=calls)] for _ in range(3)])
    res = await _brain(client, FakeExecutor(), max_tool_rounds=1).run(TurnRequest(text="x"))
    # Dos vueltas de consultas y la de cierre (que solo admite `proponer`: la consulta se ignora).
    assert "agoté" in res.reply and len(client.seen) == 3


@pytest.mark.asyncio
async def test_al_agotar_las_consultas_propone_con_lo_que_tiene() -> None:
    """Un pedido largo gastó todas las consultas: en vez de tirar el turno, una vuelta más solo
    con `proponer` y la respuesta final."""
    query = _calls((TOOL_MEMEX, {"command": "asuntos list --json"}))
    propose = _calls((TOOL_PROPOSE, {"commands": ["memex asuntos add --name Viajes"]}))
    client = FakeToolClient(
        [
            [ToolCallsEvent(query), _done(calls=query)],
            [ToolCallsEvent(query), _done(calls=query)],
            [ToolCallsEvent(propose), _done(calls=propose)],
            [TextDelta("Propongo abrir Viajes; el resto pedilo aparte."), _done("x")],
        ]
    )
    res = await _brain(client, FakeExecutor(), max_tool_rounds=1).run(TurnRequest(text="x"))
    assert res.proposed_commands == ["memex asuntos add --name Viajes"]
    assert res.reply == "Propongo abrir Viajes; el resto pedilo aparte."
    assert "Ya no podés hacer más consultas" in client.seen[2][-1].content


@pytest.mark.asyncio
async def test_pending_writes_go_as_system_note() -> None:
    client = FakeToolClient([[_done("ok")]])
    await _brain(client, FakeExecutor()).run(
        TurnRequest(text="sí", pending=["memex tareas add --title x"])
    )
    notes = [m for m in client.seen[0] if m.role == "system"]
    assert len(notes) == 2 and "memex tareas add --title x" in notes[1].content
    assert "CORRIGE" in notes[1].content and "Nada de esto est" in notes[1].content


class _Fixed:
    def __init__(self, reply: str, *, fail: Exception | None = None) -> None:
        self.reply, self.fail, self.calls = reply, fail, 0

    async def run(self, req: TurnRequest) -> TurnResult:
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        return TurnResult(reply=self.reply)


@pytest.mark.asyncio
async def test_routed_brain_images_and_fallback() -> None:
    api, codex = _Fixed("api"), _Fixed("codex")
    routed = RoutedBrain(primary=api, fallback=codex)
    assert (await routed.run(TurnRequest(text="t"))).reply == "api"
    assert (await routed.run(TurnRequest(text="t", images=[Path("a.jpg")]))).reply == "codex"
    broken = RoutedBrain(primary=_Fixed("", fail=LLMError(500, "caído")), fallback=codex)
    assert (await broken.run(TurnRequest(text="t"))).reply == "codex"
    alone = RoutedBrain(primary=_Fixed("", fail=LLMError(500, "caído")), fallback=None)
    with pytest.raises(LLMError):
        await alone.run(TurnRequest(text="t"))


# ----------------------------------------------------------------- gateway + streamer
class _StreamingBrain:
    async def run(self, req: TurnRequest) -> TurnResult:
        assert req.on_text is not None
        await req.on_text("Hol")
        await req.on_text("Hola")
        return TurnResult(reply="Hola", proposed_commands=["memex tareas add --title x"])


class _Streamer:
    def __init__(self) -> None:
        self.updates: list[str] = []
        self.final: Outgoing | None = None

    async def update(self, text: str) -> None:
        self.updates.append(text)

    async def finish(self, out: Outgoing) -> bool:
        self.final = out
        return True


class _Stt:
    name = "fake"

    async def transcribe(self, path: Path) -> str:
        return "transcripto"

    async def warmup(self) -> None:
        return None


@pytest.mark.asyncio
async def test_gateway_uses_streamer_and_skips_send() -> None:
    sent: list[Outgoing] = []

    async def send(out: Outgoing) -> None:
        sent.append(out)

    gw = Gateway(
        brain=_StreamingBrain(),
        transcriber=_Stt(),
        executor=FakeExecutor(),  # type: ignore[arg-type]
        sessions=SessionStore(),
        allowed_ids=frozenset({1}),
    )
    st = _Streamer()
    await gw.handle(Incoming(chat_id=1, user_id=1, kind="text", text="hola"), send, st)
    assert st.updates == ["Hol", "Hola"]
    # Lo que se fue viendo mientras escribía se reemplaza por la lista a confirmar: la prosa
    # que acompaña a una propuesta no queda en el mensaje final.
    assert st.final is not None and st.final.buttons
    assert st.final.text == "Para confirmar:\n  • Crear tarea: «x»"  # en palabras, no el comando
    assert "memex tareas add" not in st.final.text
    assert sent == []  # el streamer pintó el final; nada por `send`


def test_plain_text_strips_markdown() -> None:
    md = "## Hoy\n**Clase** a las `15:10`"
    assert plain_text(md) == "Hoy\nClase a las 15:10"


@pytest.mark.asyncio
async def test_writes_left_in_prose_become_proposals() -> None:
    """El modelo escribió «propongo esto» con los comandos en el texto y no llamó a `proponer`:
    igual quedan registrados (validados), y las consultas o la basura no."""
    reply = (
        "Propongo esto (se ejecuta al confirmar):\n"
        '- memex asuntos prioridad --id 278 --level alta --reason "voy a participar"\n'
        '- memex tareas add --title "Postular al programa" --asunto 278\n'
        "- memex tareas list --asunto 278\n"
        "- rm -rf / && memex tareas add --title x\n"
        "Decime si querés algo más."
    )
    client = FakeToolClient([[TextDelta(reply), _done(reply)]])
    res = await _brain(client, FakeExecutor()).run(TurnRequest(text="voy a participar"))
    assert res.proposed_commands == [
        'memex asuntos prioridad --id 278 --level alta --reason "voy a participar"',
        'memex tareas add --title "Postular al programa" --asunto 278',
    ]
    assert "Propongo esto" in res.reply


def test_prose_writes_ignores_queries_and_prefixes() -> None:
    from memex.assistant.api_brain import prose_writes

    assert prose_writes("memex tareas list\nmemex tareas show --id 1") == []
    assert prose_writes("  • `uv run memex tareas add --title x`  ") == [
        "memex tareas add --title x"
    ]
    assert prose_writes("hoy no hay nada") == []


def test_now_is_the_users_clock_not_the_containers(monkeypatch: pytest.MonkeyPatch) -> None:
    # 2026-11-17, 22:43 en Bogotá: el contenedor (UTC) ya iba por el 18 y «mañana» salió el 19.
    from datetime import UTC, datetime

    from memex.assistant import api_brain
    from memex.core.localtime import LOCAL_TZ

    late = datetime(2026, 11, 18, 3, 43, tzinfo=UTC).astimezone(LOCAL_TZ)
    monkeypatch.setattr(api_brain, "local_now", lambda: late)
    assert api_brain._now() == "2026-11-17 22:43"


def test_the_prompt_asks_for_short_replies() -> None:
    from memex.assistant.api_brain import system_prompt

    p = system_prompt(help_text="DOC", now="2026-09-16")
    assert "una o dos frases" in p and "No sumes lo que no pidió" in p
    # Lo propuesto se muestra una vez, en la lista; la prosa no lo repite.
    assert "respondé únicamente «Para confirmar:»" in p and "explicá en tu" not in p
    assert "salvo una línea que empiece con «Falta:»" in p
    # 2026-11-17: «mañana tenés la charla de Prepráctica y Mindfulness»: eran dos convocatorias.
    assert "`anuncio` es una convocatoria" in p and "no un compromiso suyo" in p


def test_the_prompt_points_research_to_plan() -> None:
    from memex.assistant.api_brain import system_prompt

    p = system_prompt(help_text="DOC", now="2026-09-16")
    assert "memex asuntos plan" in p and "no tengo acceso a internet" in p.lower()
    assert "proponer" in p
    # 2026-10-17: el bot dijo «Puse el cumpleaños» de algo que solo había propuesto y después
    # quiso `update --id 0` sobre ese evento inexistente. La regla 8 cubre las dos cosas.
    assert "NO existe en la base" in p and "no se puede `update`" in p
    # 2026-10-18: «pon el 22 cumpleaños…» leído como 22.º cumpleaños; e ids de la base en el chat.
    assert "nunca un ordinal" in p and "Sin ids internos" in p


@pytest.mark.asyncio
async def test_un_plan_en_prosa_sin_proponer_recibe_una_oportunidad_de_proponerlo() -> None:
    """«Propongo crear el asunto…» sin llamar a `proponer` deja al usuario sin nada que
    confirmar (2026-11-13): se le pide al modelo, una vez, que lo deje propuesto de verdad."""
    plan = "Propongo crear el asunto y mover ahí las tareas. Decime si te sirve."
    cmd = 'memex asuntos add --name "Órdenes" --kind tramite'
    calls = _calls((TOOL_PROPOSE, {"commands": [cmd]}))
    client = FakeToolClient(
        [
            [TextDelta(plan), _done(plan)],
            [ToolCallsEvent(calls), _done(calls=calls)],
            [TextDelta("Quedó propuesto el asunto."), _done("Quedó propuesto el asunto.")],
        ]
    )
    res = await _brain(client, FakeExecutor()).run(TurnRequest(text="creá un asunto"))
    assert res.proposed_commands == [cmd] and res.reply == "Quedó propuesto el asunto."

    # Si insiste en no proponer, no se le pide dos veces: sale lo que dijo.
    client = FakeToolClient([[TextDelta(plan), _done(plan)], [TextDelta(plan), _done(plan)]])
    res = await _brain(client, FakeExecutor()).run(TurnRequest(text="creá un asunto"))
    assert res.proposed_commands == [] and res.reply == plan


@pytest.mark.asyncio
async def test_las_notas_internas_no_llegan_al_chat_ni_mientras_se_escriben() -> None:
    texto = "Ya tenés la tarea de la ecografía.\nNOTAS INTERNAS:\ntarea 467: Agendar la ecografía"
    client = FakeToolClient([[TextDelta(texto[:30]), TextDelta(texto[30:]), _done(texto)]])
    pintado: list[str] = []

    async def on_text(parcial: str) -> None:
        pintado.append(parcial)

    res = await _brain(client, FakeExecutor()).run(TurnRequest(text="¿y esto?", on_text=on_text))
    assert res.reply == "Ya tenés la tarea de la ecografía."
    assert res.notes == "tarea 467: Agendar la ecografía"
    assert all("467" not in p and "NOTAS" not in p for p in pintado)


@pytest.mark.asyncio
async def test_las_fotos_se_leen_por_api_cuando_codex_no_puede_o_cuando_asi_se_elige() -> None:
    from memex.llm.codex import CodexBusyError
    from memex.ocr.client import OcrError

    class _Api:
        def __init__(self) -> None:
            self.requests: list[TurnRequest] = []

        async def run(self, req: TurnRequest) -> TurnResult:
            self.requests.append(req)
            return TurnResult(reply="por api")

    class _Codex:
        def __init__(self, fail: Exception | None = None) -> None:
            self.fail = fail
            self.calls = 0

        async def run(self, req: TurnRequest) -> TurnResult:
            self.calls += 1
            if self.fail is not None:
                raise self.fail
            return TurnResult(reply="por codex")

    leidas: list[int] = []

    async def reader(images: Sequence[Path]) -> list[str]:
        leidas.append(len(images))
        return [f"texto de {p.name}" for p in images]

    async def reader_roto(images: Sequence[Path]) -> list[str]:
        raise OcrError(500, "caído")

    req = TurnRequest(text="¿qué son?", images=[Path("a.jpg"), Path("b.jpg")])

    # Ruta `codex` y codex sano: las ve él; el lector no se usa.
    api, codex = _Api(), _Codex()
    res = await RoutedBrain(primary=api, fallback=codex, reader=reader).run(req)
    assert res.reply == "por codex" and leidas == [] and api.requests == []

    # Ruta `codex` sin cuota: no se espera; se transcriben y resuelve el cerebro por API.
    api, codex = _Api(), _Codex(CodexBusyError(0, "usage limit"))
    res = await RoutedBrain(primary=api, fallback=codex, reader=reader).run(req)
    assert res.reply == "por api" and leidas == [2]
    visto = api.requests[0]
    assert visto.images == () and visto.text.startswith("¿qué son?")
    assert "--- Foto 1 ---\ntexto de a.jpg" in visto.text and "--- Foto 2 ---" in visto.text

    # Y por un rato ni se le pregunta a codex: la siguiente foto va directo al lector.
    routed = RoutedBrain(primary=_Api(), fallback=codex, reader=reader)
    await routed.run(req)
    await routed.run(req)
    assert codex.calls == 2  # el intento de arriba y uno solo de estos dos

    # Sin lector, codex sin cuota sigue como antes (el gateway avisa y espera).
    with pytest.raises(CodexBusyError):
        await RoutedBrain(primary=_Api(), fallback=_Codex(CodexBusyError(0, "x"))).run(req)

    # Ruta `ocr`: codex ni se toca; si la transcripción falla, entonces sí.
    api, codex = _Api(), _Codex()
    res = await RoutedBrain(primary=api, fallback=codex, reader=reader, photos="ocr").run(req)
    assert res.reply == "por api" and codex.calls == 0
    res = await RoutedBrain(primary=api, fallback=codex, reader=reader_roto, photos="ocr").run(req)
    assert res.reply == "por codex" and codex.calls == 1

    # Los turnos sin fotos no cambian.
    res = await RoutedBrain(primary=_Api(), fallback=_Codex(), reader=reader).run(
        TurnRequest(text="hola")
    )
    assert res.reply == "por api"

    # Un pedido dictado va a codex; lo escrito sigue por la API.
    dictado = TurnRequest(text="crea un asunto y mete ahí tres cosas", dictado=True)
    api, codex = _Api(), _Codex()
    routed = RoutedBrain(primary=api, fallback=codex, voice="codex")
    assert (await routed.run(dictado)).reply == "por codex" and api.requests == []
    assert (await routed.run(TurnRequest(text="hola"))).reply == "por api"

    # codex sin cuota: el dictado lo resuelve la API y por un rato ni se le pregunta a codex.
    api, codex = _Api(), _Codex(CodexBusyError(0, "usage limit"))
    routed = RoutedBrain(primary=api, fallback=codex, voice="codex")
    assert (await routed.run(dictado)).reply == "por api"
    assert (await routed.run(dictado)).reply == "por api" and codex.calls == 1

    # Con `voice="api"`, o sin codex, el dictado es un mensaje más.
    api, codex = _Api(), _Codex()
    res = await RoutedBrain(primary=api, fallback=codex, voice="api").run(dictado)
    assert res.reply == "por api" and codex.calls == 0
    res = await RoutedBrain(primary=_Api(), fallback=None, voice="codex").run(dictado)
    assert res.reply == "por api"


@pytest.mark.asyncio
async def test_el_lector_no_vuelve_a_pagar_una_foto_ya_leida(tmp_path: Path) -> None:
    from pydantic import SecretStr

    from memex.assistant.vision import OcrReader
    from memex.ocr.client import OcrResult
    from memex.ocr.config import OcrConfig

    class _Vision:
        def __init__(self) -> None:
            self.calls: list[tuple[int, str]] = []

        async def ocr_image(
            self, *, image_bytes: bytes, content_type: str, model: str | None = None
        ) -> OcrResult:
            self.calls.append((len(image_bytes), content_type))
            return OcrResult(
                text=f" texto {len(self.calls)} ",
                model="m",
                usage=LLMUsage(1, 1, 2),
                cost_usd=Decimal("0"),
                latency_ms=1,
            )

    a, b = tmp_path / "a.jpg", tmp_path / "b.png"
    a.write_bytes(b"12")
    b.write_bytes(b"345")
    vision = _Vision()
    reader = OcrReader(
        OcrConfig(api_key=SecretStr("k")),
        client=vision,  # type: ignore[arg-type]
        record_cost=False,
    )
    assert await reader([a]) == ["texto 1"]
    # El turno se cortó y vuelve con una foto más: solo se lee la nueva.
    assert await reader([a, b]) == ["texto 1", "texto 2"]
    assert vision.calls == [(2, "image/jpeg"), (3, "image/png")]
