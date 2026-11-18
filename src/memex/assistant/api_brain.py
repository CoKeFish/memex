"""Cerebro por API directa con herramientas y streaming (el reemplazo rápido de `CodexBrain`).

Medido 2026-09-09: un turno con `codex exec` tardaba p50 31 s (10 a 63 s) porque cada mensaje es una
corrida entera de un agente de código (arranque, leer la ayuda, varios `memex … --json`, razonar).
Acá el mismo contrato (`TurnRequest` → `TurnResult`) se cumple con una llamada de chat con
herramientas a un proveedor OpenAI-compatible (DeepSeek v4-flash por default, cambiable por
`llm_consumer_settings` consumer `assistant_brain`): el modelo pide `memex(command)` para
consultar, `proponer(commands)` para dejar escrituras a confirmar, y el texto de la respuesta
llega en streaming (`TurnRequest.on_text`) para pintarlo en el chat mientras se genera.

Las escrituras siguen bloqueadas en el código, no en el prompt: `memex(...)` rechaza cualquier
verbo de escritura (`looks_like_write`) y le dice al modelo que use `proponer`. El usuario confirma
y el `CommandExecutor` del gateway ejecuta, igual que antes.

`RoutedBrain` decide por turno: fotos → codex (DeepSeek no ve imágenes); el resto → API, y si la
API falla (red, cuota, 4xx) cae a codex para no dejar el mensaje sin respuesta.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from memex.assistant.brain import (
    REGLAS_COMUNES,
    Brain,
    TurnRequest,
    TurnResult,
    looks_like_write,
)
from memex.assistant.executor import CommandRejected, ExecResult, matches_prefix, normalize
from memex.assistant.vision import transcripcion
from memex.core.localtime import local_now
from memex.llm.client import LLMError
from memex.llm.codex import CodexBusyError, CodexError, CodexUnavailableError
from memex.llm.tools import (
    AgentMessage,
    StreamDone,
    TextDelta,
    ToolCall,
    ToolCallsEvent,
    ToolSpec,
    ToolStreamClient,
)
from memex.logging import get_logger
from memex.ocr.client import OcrError

_log = get_logger("memex.assistant.api_brain")

#: Lee el texto de unas fotos (una transcripción por foto, en orden).
Reader = Callable[[Sequence[Path]], Awaitable[list[str]]]

TOOL_MEMEX = "memex"
TOOL_PROPOSE = "proponer"

TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name=TOOL_MEMEX,
        description=(
            "Ejecuta un comando de CONSULTA del CLI memex y devuelve su salida. Pasá el comando "
            'SIN el prefijo `memex` (p. ej. "calendario list --since 2026-09-09 --json"). Solo '
            "lecturas: list, show, search, summary, help, --help. Las escrituras se rechazan."
        ),
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Subcomando y opciones, sin `memex`."}
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    ),
    ToolSpec(
        name=TOOL_PROPOSE,
        description=(
            "Deja registradas escrituras EXACTAS (`memex <dominio> <verbo> ...`) para que el "
            "usuario las confirme. NO las ejecuta. Usala para register, add, close, rename, "
            "merge, rm, update, estado, fijar, set-*, relate, start/end, annotate."
        ),
        parameters={
            "type": "object",
            "properties": {
                "commands": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Comandos completos que empiezan por `memex `.",
                }
            },
            "required": ["commands"],
            "additionalProperties": False,
        },
    ),
)

#: Al agotar las consultas, una última vuelta solo con `proponer`: un pedido largo no se pierde.
_SOLO_PROPONER: tuple[ToolSpec, ...] = tuple(t for t in TOOLS if t.name == TOOL_PROPOSE)
_CIERRE = (
    "Ya no podés hacer más consultas en este turno. Con lo que ya averiguaste (los ids que "
    "viste o que traía el mensaje sirven), llamá AHORA a `proponer` con todas las escrituras "
    "que el usuario pidió y que puedas armar, y después decí en una frase solo qué parte no "
    "alcanzaste a resolver, para que la pida aparte; lo propuesto ya se le muestra."
)
_SIN_CIERRE = (
    "No pude terminar la consulta: agoté las idas y vueltas con el sistema. "
    "Probá con un pedido más acotado."
)
_CIERRE_SIN_TEXTO = "Dejé propuesto lo que alcancé a resolver; si falta algo, pedímelo aparte."


#: Lo que sigue a esta línea en la respuesta son notas internas: no van al chat.
NOTES_MARK = "NOTAS INTERNAS:"


def split_notes(text: str) -> tuple[str, str]:
    """(respuesta para el chat, notas internas). Sin la marca, todo es respuesta."""
    head, sep, tail = text.partition(NOTES_MARK)
    return (head.rstrip(), tail.strip()) if sep else (text, "")


#: La respuesta habla de una propuesta («propongo…», «quedaría propuesto…», o el «Para
#: confirmar:» que se le pide cuando no tiene nada que agregar a la lista).
_PROSE_PROPOSAL_RE = re.compile(
    r"\bpropon(go|emos|dría|iendo)\b|\bpropuest[oa]s?\b|\bpara confirmar\b", re.I
)
_NUDGE_PROPOSE = (
    "Tu respuesta habla de una propuesta, pero no llamaste a `proponer`: el usuario no "
    "tiene nada que confirmar. Si corresponde hacer esos cambios, llamá ahora a "
    "`proponer` con los comandos exactos y completos (la variante más razonable; el "
    "usuario la corrige si quería otra) y después respondé. Si en realidad no hay nada que "
    "cambiar, respondé sin decir que proponés algo."
)


class Executor(Protocol):
    async def run(self, command: str) -> ExecResult: ...


def system_prompt(*, help_text: str, now: str) -> str:
    return (
        "Sos el asistente personal de memex, el sistema de memoria del usuario. Tu única vía al "
        "sistema son dos herramientas:\n"
        f"- `{TOOL_MEMEX}(command)`: ejecuta un comando de CONSULTA del CLI `memex` y te devuelve "
        "la salida (usá --json cuando exista). Podés llamarla varias veces.\n"
        f"- `{TOOL_PROPOSE}(commands)`: registra escrituras exactas para que el usuario las "
        "confirme; el sistema las ejecuta por vos DESPUÉS de la confirmación.\n\n"
        "Documentación del CLI (salida de `memex help`):\n\n"
        f"{help_text}\n\n"
        "Reglas:\n"
        f"1. CONSULTAS: llamá `{TOOL_MEMEX}` con el comando adecuado y respondé con los datos, en "
        "español y corto.\n"
        "2. ESCRITURAS (register, add, close, reopen, rename, merge, rm, delete, unify, set-*, "
        f"relate, start/end, update, estado, fijar, annotate, cancel): NUNCA por `{TOOL_MEMEX}`; "
        f"usá `{TOOL_PROPOSE}` con comandos completos que empiecen por `memex `; el sistema le "
        "muestra al usuario la lista de lo propuesto. Si el usuario solo pide algo que es una "
        "escritura, proponela sin pedir permiso de nuevo.\n"
        "3. Si no existe un comando para lo pedido, decilo claramente y sugerí la alternativa más "
        "cercana. No inventes datos, banderas ni comandos; ante la duda pedí `--help`.\n"
        f"4. Fechas relativas («hoy», «el viernes que viene») se resuelven con la fecha actual "
        f"({now}, zona America/Bogota). «El 22» (un número solo, sin mes) es el día 22 del mes "
        "en curso o, si ya pasó, del siguiente; nunca un ordinal («22.º»).\n"
        "5. Tu respuesta final es texto plano para un chat: sin markdown (nada de **negritas** "
        "ni #), frases cortas, los datos primero. No repitas la salida cruda de los comandos: "
        "resumila. Sin ids internos (#891, id=12): la persona ve nombres y fechas, no "
        "números de la base.\n"
        '6. Vos NO tenés internet, pero `memex asuntos plan --id <id> --context "..."` SÍ: busca '
        "en la web (solo fuentes oficiales, tarda varios minutos) y arma los pasos: qué hacer, "
        "dónde, requisitos, fechas, costos. Cuando el usuario pida buscar información, "
        "investigar, averiguar requisitos o «qué tengo que hacer» para algo, proponé `plan` "
        "(con el enlace o lo que dijo, en --context); si el asunto no existe, proponé antes "
        "`memex asuntos add`. Nunca contestes «no tengo acceso a internet» sin proponer `plan`.\n"
        "7. Toda escritura pasa por `proponer`. Un comando `memex …` escrito solo en el texto no "
        "existe para el sistema: el usuario no tiene qué confirmar.\n"
        "8. Una propuesta NO está hecha hasta que el usuario la confirme: redactala como propuesta "
        "(«Propongo…», «Quedaría…»), nunca como hecho («Puse…», «Agregué…»); hecho consumado solo "
        "para las escrituras de ejecución inmediata que te indique el sistema. Lo propuesto y no "
        "confirmado NO existe en la base: no tiene id y no se puede `update`; si el usuario lo "
        "corrige, proponé de nuevo el comando completo ya corregido.\n"
        "9. Las consultas por turno son pocas: no las gastes en lo que ya sabés. Si el mensaje "
        "trae lo que el usuario está viendo en la app con sus ids, esos ids valen: usalos "
        "directo y consultá solo el dato que te falte para armar un comando. Un pedido con "
        "muchas partes se propone entero, en un solo `proponer`.\n"
        "10. Los nombres dictados por voz o escritos de memoria llegan cambiados («Andina» por "
        "«Andino», «SDF» por «SEF»). Antes de decir que algo no existe, tomá el más parecido "
        "de lo que hay en pantalla o en memex y decí cuál tomaste.\n"
        f"{REGLAS_COMUNES}"
        "- Al final de tu respuesta, si en este turno identificaste elementos de memex que puedan "
        "hacer falta después (tareas, asuntos, eventos, pagos), agregá una línea que diga solo "
        f"`{NOTES_MARK}` y debajo una línea por elemento: tipo, id, nombre, a qué asunto pertenece "
        "y qué le falta. El sistema quita esa parte antes de mostrar la respuesta: ahí SÍ van los "
        "ids. Son tu memoria para el próximo mensaje.\n"
    )


def _history_messages(history: Sequence[tuple[str, str]]) -> list[AgentMessage]:
    out: list[AgentMessage] = []
    for role, text in history:
        out.append(AgentMessage("assistant" if role == "asistente" else "user", text))
    return out


_PROSE_CMD_RE = re.compile(r"^\s*(?:[-*•]\s*)?`?((?:uv run )?memex\s+[^`\n]+?)`?\s*$")


def prose_writes(reply: str) -> list[str]:
    """Comandos de ESCRITURA que el modelo dejó escritos línea por línea en la respuesta (en vez
    de pasarlos por `proponer`): validados con la misma regla que una propuesta (`normalize`) y
    filtrados a los que son escritura (`looks_like_write`). Las consultas se ignoran."""
    out: list[str] = []
    for line in reply.splitlines():
        m = _PROSE_CMD_RE.match(line)
        if m is None:
            continue
        full = f"memex {_strip_memex_prefix(m.group(1))}"
        try:
            normalize(full)
        except CommandRejected:
            continue
        if looks_like_write(full) and full not in out:
            out.append(full)
    return out


def _strip_memex_prefix(command: str) -> str:
    s = command.strip()
    for prefix in ("memex ", "uv run memex "):
        if s.startswith(prefix):
            return s[len(prefix) :].strip()
    return s


@dataclass
class _ToolOutcome:
    content: str
    command: str | None = None
    exit_code: int | None = None
    proposed: list[str] | None = None


class ApiBrain:
    """Un turno = una conversación con herramientas (hasta `max_tool_rounds` idas y vueltas)."""

    def __init__(
        self,
        *,
        client: ToolStreamClient,
        help_text: str,
        executor: Executor,
        model: str | None = None,
        max_tool_rounds: int = 10,
        temperature: float | None = 0.2,
        user_id: int = 1,
        record_cost: bool = True,
    ) -> None:
        self._client = client
        self._help_text = help_text
        self._executor = executor
        self._model = model
        self._max_rounds = max_tool_rounds
        self._temperature = temperature
        self._user_id = user_id
        self._record_cost = record_cost

    async def summarize(self, previous: str, messages: Sequence[tuple[str, str]]) -> str:
        """Resume lo viejo de una conversación larga (lo usa el gateway al compactar)."""
        return await summarize(
            self._client,
            previous,
            messages,
            model=self._model,
            user_id=self._user_id,
            record_cost=self._record_cost,
        )

    async def run(self, req: TurnRequest) -> TurnResult:
        started = time.monotonic()
        messages: list[AgentMessage] = [
            AgentMessage("system", system_prompt(help_text=self._help_text, now=_now())),
            *_history_messages(req.history),
        ]
        if req.pending:
            messages.append(
                AgentMessage(
                    "system",
                    "Hay escrituras propuestas que el usuario aún NO confirmó. Si su mensaje es "
                    "una confirmación, decile que use el botón; si CORRIGE una de estas, proponé "
                    "la versión corregida completa (una propuesta nueva; la anterior queda sin "
                    "confirmar y decile que la ignore); si no, no las vuelvas a proponer. Nada de "
                    "esto está en la base todavía:\n" + "\n".join(f"  {c}" for c in req.pending),
                )
            )
        if req.auto_execute:
            messages.append(
                AgentMessage(
                    "system",
                    "Estas escrituras el sistema las ejecuta DE INMEDIATO al recibirlas por "
                    f"`{TOOL_PROPOSE}`, sin pedir confirmación: "
                    + ", ".join(f"`memex {p}`" for p in req.auto_execute)
                    + ". Proponelas igual (exactas), pero redactá la respuesta como hecho "
                    "consumado («Registré…»), no como propuesta ni pidiendo confirmación.",
                )
            )
        messages.append(AgentMessage("user", req.text))

        commands: list[tuple[str, int | None]] = []
        proposed: list[str] = []
        tokens = 0
        cost = Decimal("0")
        reply = ""
        rounds = 0
        nudged = False

        async def ronda(tools: Sequence[ToolSpec]) -> tuple[str, tuple[ToolCall, ...]]:
            nonlocal tokens, cost
            text_parts: list[str] = []
            calls: tuple[ToolCall, ...] = ()
            async for ev in self._client.stream_tools(
                messages, tools=tools, model=self._model, temperature=self._temperature
            ):
                if isinstance(ev, TextDelta):
                    text_parts.append(ev.text)
                    if req.on_text is not None:
                        # Las notas internas no se pintan en el chat mientras llegan.
                        await req.on_text(split_notes("".join(text_parts))[0])
                elif isinstance(ev, ToolCallsEvent):
                    calls = ev.calls
                elif isinstance(ev, StreamDone):
                    tokens += ev.usage.total_tokens
                    cost += ev.cost_usd
                    if self._record_cost:
                        await _record(ev, user_id=self._user_id)
            return "".join(text_parts).strip(), calls

        for _round in range(self._max_rounds + 1):
            rounds = _round
            reply, calls = await ronda(TOOLS)
            if not calls:
                if (
                    not proposed
                    and not nudged
                    and _PROSE_PROPOSAL_RE.search(reply)
                    and not prose_writes(reply)
                ):
                    # Dijo «propongo…» y no llamó a `proponer`: el usuario leería un plan
                    # sin nada que confirmar (2026-11-13). Una sola oportunidad de dejarlo
                    # propuesto de verdad.
                    nudged = True
                    _log.info("assistant.brain.nudge_propose")
                    messages.append(AgentMessage("assistant", reply))
                    messages.append(AgentMessage("system", _NUDGE_PROPOSE))
                    reply = ""
                    continue
                break
            messages.append(AgentMessage("assistant", reply, tool_calls=calls))
            outcomes = await asyncio.gather(*(self._tool(c, req.auto_execute) for c in calls))
            for call, oc in zip(calls, outcomes, strict=True):
                if oc.command is not None:
                    commands.append((oc.command, oc.exit_code))
                if oc.proposed:
                    proposed.extend(c for c in oc.proposed if c not in proposed)
                messages.append(
                    AgentMessage("tool", oc.content, tool_call_id=call.id, name=call.name)
                )
            # El texto parcial que acompañó a las herramientas no es la respuesta final: se
            # reinicia en la próxima vuelta (el streaming del chat lo reemplaza).
            reply = ""
        else:
            # Se acabaron las consultas y el modelo seguía pidiendo más (pedido largo dictado
            # por voz, 2026-11-13: 23 consultas y ninguna propuesta). No se tira el turno: una
            # vuelta más, solo con `proponer`, y la respuesta.
            _log.info("assistant.brain.closing", commands=len(commands), proposed=len(proposed))
            messages.append(AgentMessage("system", _CIERRE))
            reply, calls = await ronda(_SOLO_PROPONER)
            calls = tuple(c for c in calls if c.name == TOOL_PROPOSE)
            if calls:
                messages.append(AgentMessage("assistant", reply, tool_calls=calls))
                for call in calls:
                    oc = await self._tool(call, req.auto_execute)
                    if oc.proposed:
                        proposed.extend(c for c in oc.proposed if c not in proposed)
                    messages.append(
                        AgentMessage("tool", oc.content, tool_call_id=call.id, name=call.name)
                    )
                reply, _ = await ronda(_SOLO_PROPONER)
            reply = reply or (_CIERRE_SIN_TEXTO if proposed else _SIN_CIERRE)
        # Red de seguridad: si el modelo dejó escrituras en el texto sin pasar por `proponer`,
        # se registran igual (validadas como cualquier propuesta); si no, el usuario ve
        # «propongo esto» y no tiene qué confirmar.
        for cmd in prose_writes(reply):
            if cmd not in proposed:
                proposed.append(cmd)
        reply, notes = split_notes(reply)
        reply = plain_text(reply) or "(sin respuesta)"
        result = TurnResult(
            reply=reply,
            proposed_commands=proposed,
            commands=commands,
            tokens=tokens,
            elapsed_s=time.monotonic() - started,
            raw_last_message=reply,
            notes=notes,
        )
        _log.info(
            "assistant.brain.turn",
            engine="api",
            model=self._model or "",
            rounds=rounds,
            commands=len(commands),
            failed=len(result.failed_commands),
            proposed=len(proposed),
            tokens=tokens,
            cost_usd=str(cost),
            elapsed_s=round(result.elapsed_s, 1),
        )
        return result

    async def _tool(self, call: ToolCall, auto_execute: Sequence[str] = ()) -> _ToolOutcome:
        if call.name == TOOL_PROPOSE:
            raw = call.arguments.get("commands")
            items = [str(c) for c in raw] if isinstance(raw, list) else []
            accepted: list[str] = []
            rejected: list[str] = []
            for c in items:
                full = f"memex {_strip_memex_prefix(c)}"
                try:
                    normalize(full)
                except CommandRejected as e:
                    rejected.append(f"{c} ({e})")
                    continue
                accepted.append(full)
            auto = [c for c in accepted if matches_prefix(c, auto_execute)]
            parts = [
                f"Registrados: {len(accepted)} comando(s); {len(auto)} se ejecutan de inmediato "
                "(sin confirmación) y el resto queda a confirmación del usuario."
                if auto
                else f"Registrados para confirmación del usuario: {len(accepted)} comando(s)."
            ]
            if rejected:
                parts.append("Rechazados (no son comandos memex válidos): " + "; ".join(rejected))
            return _ToolOutcome(" ".join(parts), proposed=accepted)
        if call.name == TOOL_MEMEX:
            raw_cmd = call.arguments.get("command")
            if not isinstance(raw_cmd, str) or not raw_cmd.strip():
                return _ToolOutcome("Falta `command` (string).")
            full = f"memex {_strip_memex_prefix(raw_cmd)}"
            if looks_like_write(full):
                return _ToolOutcome(
                    f"RECHAZADO: `{full}` es una escritura. No la ejecuto: ponela en "
                    f"`{TOOL_PROPOSE}` para que el usuario la confirme.",
                    command=full,
                    exit_code=None,
                )
            try:
                res = await self._executor.run(full)
            except CommandRejected as e:
                return _ToolOutcome(f"RECHAZADO: {e}", command=full, exit_code=None)
            body = res.output or "(sin salida)"
            head = f"exit {res.exit_code}\n" if res.exit_code != 0 else ""
            return _ToolOutcome(f"{head}{body}", command=full, exit_code=res.exit_code)
        return _ToolOutcome(f"Herramienta desconocida: {call.name}.")


def plain_text(text: str) -> str:
    """Quita el markdown que el modelo insiste en usar (**negritas**, `código`, # títulos):
    Telegram y la terminal lo muestran literal."""
    out_lines: list[str] = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("#"):
            line = stripped.lstrip("#").strip()
        out_lines.append(line.replace("**", "").replace("`", ""))
    return "\n".join(out_lines).strip()


def _now() -> str:
    """«Ahora» para resolver fechas relativas: en la zona del usuario, no la del contenedor."""
    return local_now().strftime("%Y-%m-%d %H:%M")


async def _record(done: StreamDone, *, user_id: int) -> None:
    """Persiste la llamada en `llm_calls` (purpose `assistant_brain`) sin bloquear el loop."""
    try:
        from memex.core.observability import record_llm_call

        await asyncio.to_thread(
            record_llm_call,
            user_id=user_id,
            purpose="assistant_brain",
            model=done.model,
            prompt_tokens=done.usage.prompt_tokens,
            completion_tokens=done.usage.completion_tokens,
            cost_usd=done.cost_usd,
            latency_ms=done.latency_ms,
            status="ok",
            cache_hit_tokens=done.usage.cache_hit_tokens,
        )
    except Exception as e:  # la contabilidad no puede tumbar el turno
        _log.warning("assistant.brain.record_failed", error=str(e)[:200])


_SUMMARY_PROMPT = (
    "Vas a resumir una conversación entre una persona y su asistente de memoria personal, para "
    "que el asistente pueda seguirla sin releerla. Escribí un resumen en texto plano, sin "
    "markdown y sin relleno, de 1500 caracteres como mucho. Conservá: qué pidió la persona; qué "
    "quedó hecho (las escrituras ejecutadas, con los nombres y fechas de lo creado o cambiado); "
    "qué se propuso y sigue sin confirmar; los datos concretos que se mencionaron (fechas, "
    "montos, nombres, lugares, plazos) y lo que la persona decidió o prefirió. No inventes nada "
    "que no esté en la conversación. Si te doy un resumen anterior, integralo: el resultado "
    "reemplaza a ese resumen."
)


async def summarize(
    client: ToolStreamClient,
    previous: str,
    messages: Sequence[tuple[str, str]],
    *,
    model: str | None = None,
    user_id: int = 1,
    record_cost: bool = True,
) -> str:
    """Resume la parte vieja de una conversación (más el resumen que ya hubiera). Una llamada
    sin herramientas al mismo proveedor del cerebro."""
    transcript = "\n".join(f"[{role}] {text}" for role, text in messages)
    body = (
        f"Resumen anterior:\n{previous}\n\n" if previous.strip() else ""
    ) + f"Conversación a resumir:\n{transcript}"
    parts: list[str] = []
    async for ev in client.stream_tools(
        [AgentMessage("system", _SUMMARY_PROMPT), AgentMessage("user", body)],
        tools=(),
        model=model,
        temperature=0.1,
    ):
        if isinstance(ev, TextDelta):
            parts.append(ev.text)
        elif isinstance(ev, StreamDone) and record_cost:
            await _record(ev, user_id=user_id)
    return plain_text("".join(parts)).strip()


#: Tras un «no puedo» de codex con fotos, cuánto se lee directo por API antes de reintentarlo.
_CODEX_RETRY_S = 600.0


class RoutedBrain:
    """Decide por turno quién lo resuelve.

    Sin fotos: `primary` (API) y, si la API falla con un `LLMError`, `fallback` (codex).

    Con fotos hay dos caminos, elegidos con `photos`:
    - `codex`: codex las ve directo. Si no puede ahora (sin cuota, ocupado, sesión caída) y hay
      `reader`, las fotos se transcriben y el turno lo resuelve `primary` sobre el texto, en vez
      de dejar al usuario esperando horas.
    - `ocr`: se transcriben con `reader` y resuelve `primary`; si la transcripción falla, codex.

    Dictados con `voice="codex"`: codex primero y, si no puede ahora, `primary`.
    """

    def __init__(
        self,
        *,
        primary: Brain,
        fallback: Brain | None,
        reader: Reader | None = None,
        photos: str = "codex",
        voice: str = "api",
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._reader = reader
        self._photos = photos
        self._voice = voice
        #: Hasta cuándo (reloj monótono) no se le vuelve a preguntar a codex por fotos: acaba
        #: de decir que no puede, y cada intento son ~10 s perdidos antes de leer por API.
        self._codex_down_until = 0.0

    async def summarize(self, previous: str, messages: Sequence[tuple[str, str]]) -> str:
        fn = getattr(self._primary, "summarize", None)
        if fn is None:
            raise LLMError(0, "el cerebro principal no sabe resumir")
        return str(await fn(previous, messages))

    async def run(self, req: TurnRequest) -> TurnResult:
        if req.images:
            return await self._run_photos(req)
        if req.dictado and self._voice == "codex" and self._fallback is not None:
            return await self._run_voice(req)
        return await self._run_text(req, req)

    async def _run_voice(self, req: TurnRequest) -> TurnResult:
        """Un dictado: codex primero (resuelve mejor los pedidos largos y con nombres mal
        oídos); si no puede ahora, la API, para no dejar al usuario esperando."""
        assert self._fallback is not None
        if time.monotonic() >= self._codex_down_until:
            try:
                return await self._fallback.run(req)
            except CodexError as e:
                self._codex_down_until = time.monotonic() + _CODEX_RETRY_S
                _log.warning(
                    "assistant.brain.voice_via_api",
                    reason=(getattr(e, "body", None) or str(e))[:200],
                )
        return await self._primary.run(req)

    async def _run_text(self, req: TurnRequest, original: TurnRequest) -> TurnResult:
        """`req` por la API; si la API falla, `original` (con sus fotos, si las tenía) a codex."""
        try:
            return await self._primary.run(req)
        except LLMError as e:
            if self._fallback is None or not e.fallback_ok:
                raise
            _log.warning(
                "assistant.brain.fallback",
                reason=str(e)[:200],
                status=getattr(e, "status_code", 0),
            )
            return await self._fallback.run(original)

    async def _run_photos(self, req: TurnRequest) -> TurnResult:
        codex_fuera = time.monotonic() < self._codex_down_until
        if self._reader is not None and (
            self._photos == "ocr" or self._fallback is None or codex_fuera
        ):
            try:
                return await self._run_read(req)
            except OcrError as e:
                if self._fallback is None:
                    raise LLMError(0, f"no pude leer las fotos: {e}") from e
                _log.warning("assistant.brain.ocr_failed", error=str(e)[:200])
                return await self._fallback.run(req)
        if self._fallback is None:
            raise LLMError(0, "no hay con qué leer fotos (ni codex ni lector por API)")
        try:
            return await self._fallback.run(req)
        except (CodexBusyError, CodexUnavailableError) as e:
            if self._reader is None:
                raise
            # codex no puede ahora: que el usuario no espere horas por una foto.
            self._codex_down_until = time.monotonic() + _CODEX_RETRY_S
            _log.warning(
                "assistant.brain.photos_via_ocr",
                reason=(getattr(e, "body", None) or str(e))[:200],
                images=len(req.images),
            )
            try:
                return await self._run_read(req)
            except OcrError as ocr:
                raise LLMError(0, f"no pude leer las fotos: {ocr}") from ocr

    async def _run_read(self, req: TurnRequest) -> TurnResult:
        assert self._reader is not None
        started = time.monotonic()
        textos = await self._reader(req.images)
        _log.info(
            "assistant.brain.photos_read",
            images=len(textos),
            chars=sum(len(t) for t in textos),
            elapsed_s=round(time.monotonic() - started, 1),
        )
        leido = replace(req, text=f"{req.text}\n\n{transcripcion(textos)}", images=())
        return await self._run_text(leido, req)


__all__ = [
    "TOOLS",
    "ApiBrain",
    "Executor",
    "RoutedBrain",
    "plain_text",
    "system_prompt",
]
