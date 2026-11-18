"""La lógica del asistente, independiente del transporte (Telegram hoy; cualquier canal que entregue
`Incoming` y acepte `Outgoing` mañana). Flujo por mensaje:

1. allowlist (solo los ids configurados);
2. si es un comando del chat (`/nuevo`, `/sesiones`, `/parar`…), se atiende sin cerebro;
3. si hay escrituras pendientes y el mensaje es «sí»/«no» (o el botón), ejecutar/cancelar;
4. un turno a la vez por chat. En un canal `interruptible` (Telegram), un mensaje que llega
   mientras el cerebro trabaja REEMPLAZA ese turno: se cancela y lo que el usuario había mandado
   se suma a lo nuevo, así «ocho fotos y después la instrucción» tiene una sola respuesta;
5. si es audio, transcribir (seam `stt`); si es foto, va como imagen del prompt;
6. turno del cerebro (API con herramientas y streaming por default; codex para fotos y como
   fallback); ante cuota/ocupado de codex avisa y ESPERA reintentando (regla del proyecto);
7. la respuesta al usuario (pintada en vivo si el canal dio un `Streamer`) + las escrituras
   propuestas con botones de confirmación.

La conversación dura hasta que el dueño abre otra (`session.py`, `sesiones.py`); cuando crece,
lo viejo se resume con `summarizer` y lo reciente queda textual.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from memex.assistant import comandos, sesiones, turnos
from memex.assistant.brain import (
    Brain,
    CodexBusyError,
    CodexError,
    CodexUnavailableError,
    TurnRequest,
    TurnResult,
)
from memex.assistant.executor import (
    CommandExecutor,
    CommandRejected,
    for_humans,
    matches_prefix,
)
from memex.assistant.humanize import describe, failure_detail, nombres_de, plain_detail
from memex.assistant.pistas import nombres_en, texto_pistas
from memex.assistant.session import (
    Carga,
    ChatSession,
    SessionStore,
    TurnoActivo,
    parse_confirmation,
)
from memex.assistant.stt import SttError, Transcriber
from memex.assistant.vistas import PISTA_VISTAS, vistas_de
from memex.core.localtime import LOCAL_TZ
from memex.llm.client import LLMError, LLMQuotaError
from memex.logging import get_logger

_log = get_logger("memex.assistant.gateway")

CONFIRM = "memex:confirm"
CANCEL = "memex:cancel"
#: Botón del aviso de grupo nuevo: `memex:chat:<id>:<cercano|abierto|no>`.
CHAT_NUEVO = "memex:chat:"

#: Usuario de memex dueño de lo que llega por un canal de chat (instalación de una persona).
OWNER_USER_ID = 1

_FOTO_SOLA = (
    "Foto adjunta sin texto: interpretala (recibo, pantallazo, invitación) y proponé lo que "
    "corresponda."
)
_FOTOS_SOLAS = (
    "{n} fotos adjuntas sin texto: interpretalas en conjunto (recibos, órdenes, pantallazos) y "
    "proponé lo que corresponda, una sola vez para todas."
)
_SUMADO = "⏩ Voy sumando lo que mandes y respondo todo junto."
_DETENIDO = "⏹ Detenido."

_MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")

ChatDecider = Callable[[int, str], Awaitable[str]]
#: (resumen previo, mensajes viejos como (rol, texto)) → resumen nuevo.
Summarizer = Callable[[str, Sequence[tuple[str, str]]], Awaitable[str]]


async def _decidir_chat(chat_row_id: int, decision: str) -> str:
    from memex.chats_nuevos.cliente import decidir_por_api

    return await decidir_por_api(chat_row_id, decision)


#: La línea con que el cerebro dice qué parte del pedido no quedó propuesta («Falta: …»).
_FALTA_RE = re.compile(r"\s*falta\s*:\s*(?!nada\b)\S", re.IGNORECASE)
_FALTA_MAX = 200


def _solo_avisos(reply: str) -> str:
    """De la prosa que acompaña a una propuesta, solo la línea «Falta: …»: la parte del pedido
    que no quedó en la lista. Todo lo demás repite lo que la lista ya dice."""
    for linea in reply.splitlines():
        if _FALTA_RE.match(linea):
            linea = linea.strip()
            return linea if len(linea) <= _FALTA_MAX else linea[: _FALTA_MAX - 1].rstrip() + "…"
    return ""


def _solo_anuncia(reply: str) -> bool:
    """La respuesta no dice nada más que «acá va la lista»: vacía, o el «Para confirmar:» que
    el cerebro pone cuando no tiene nada que agregar."""
    return reply.strip().rstrip(":.").strip().lower() in ("", "para confirmar", "(sin respuesta)")


def _token(data: str, prefix: str) -> str | None:
    """`memex:confirm:ab12cd` → `ab12cd`; `memex:confirm` (botón viejo) → None = la más reciente."""
    rest = data[len(prefix) :].lstrip(":").strip()
    return rest or None


def _cuando(dt: datetime) -> str:
    local = (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(LOCAL_TZ)
    hoy = datetime.now(LOCAL_TZ).date()
    hora = f"{local.hour:02d}:{local.minute:02d}"
    if local.date() == hoy:
        return f"hoy {hora}"
    return f"{local.day} {_MESES[local.month - 1]} {hora}"


Kind = Literal["text", "voice", "photo", "callback"]


@dataclass(frozen=True)
class Incoming:
    chat_id: int
    user_id: int
    kind: Kind
    text: str = ""
    audio: Path | None = None
    images: Sequence[Path] = ()
    callback_data: str | None = None
    #: Lo que el usuario tiene en pantalla al hablar (la app lo manda: «está viendo el
    #: asunto X, con estos subasuntos»). Va al cerebro junto al pedido para que «metelo
    #: dentro de la beca» se entienda sin repetir nombres. Vacío en Telegram.
    context: str = ""
    #: El canal sabe dibujar vistas (la app): las consultas del turno vuelven como datos
    #: (`vistas.py`) y el cerebro contesta corto en vez de listar en texto.
    views: bool = False
    #: Por dónde llegó (`app` | `telegram`): queda en el turno guardado.
    channel: str = "telegram"
    #: El canal entrega cada mensaje por separado y sin esperar la respuesta del anterior
    #: (Telegram): un mensaje nuevo reemplaza el turno en curso y se responde todo junto, y los
    #: archivos adjuntos pasan a ser del gateway (los borra él al terminar). Un canal de pedido y
    #: respuesta (la app) deja esto apagado: sus turnos hacen fila.
    interruptible: bool = False

    @property
    def owner(self) -> int:
        """El usuario de memex dueño del turno. La app manda el suyo; en Telegram `user_id` es el
        id de Telegram (sirve para la allowlist, no existe en `users`)."""
        return self.user_id if self.channel == "app" else OWNER_USER_ID


@dataclass
class Outgoing:
    text: str
    #: (etiqueta, callback_data) → botones inline; vacío = sin botones.
    buttons: list[tuple[str, str]] = field(default_factory=list)
    #: Vistas para la app (agenda, tareas, movimientos…); Telegram las ignora.
    views: list[dict[str, Any]] = field(default_factory=list)


Sender = Callable[[Outgoing], Awaitable[None]]


class Streamer(Protocol):
    """Salida PROGRESIVA de un turno (opcional, la da el canal): `update` recibe el texto
    acumulado mientras el cerebro lo genera; `finish` recibe la respuesta final y devuelve True
    si la pintó (entonces el gateway no la vuelve a mandar con `send`). Un canal puede dar además
    `abort(texto)`: reemplaza lo parcial ya pintado por un aviso cuando el turno se corta."""

    async def update(self, text: str) -> None: ...

    async def finish(self, out: Outgoing) -> bool: ...


@dataclass
class _Entrada:
    inc: Incoming
    send: Sender
    streamer: Streamer | None


def _borrar(paths: Sequence[Path | None]) -> None:
    for p in paths:
        if p is None:
            continue
        with contextlib.suppress(OSError):
            p.unlink(missing_ok=True)


class Gateway:
    def __init__(
        self,
        *,
        brain: Brain,
        transcriber: Transcriber,
        executor: CommandExecutor,
        sessions: SessionStore,
        allowed_ids: frozenset[int],
        codex_wait_s: float = 300.0,
        codex_wait_max_s: float = 6 * 3600.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        auto_execute: Sequence[str] = (),
        chat_decider: ChatDecider = _decidir_chat,
        summarizer: Summarizer | None = None,
        series_wait_s: float = 30.0,
        photo_grace_s: float = 20.0,
        known_names: Callable[[int], Sequence[str]] | None = None,
    ) -> None:
        #: Nombres que memex conoce del usuario (asuntos en curso): contra ellos se compara lo
        #: dictado para avisarle al cerebro de un nombre mal transcrito. Sin él, solo la pantalla.
        self._known_names = known_names
        self._brain = brain
        self._chat_decider = chat_decider
        self._stt = transcriber
        self._executor = executor
        self._sessions = sessions
        self._allowed = allowed_ids
        self._wait_s = codex_wait_s
        self._wait_max_s = codex_wait_max_s
        self._sleep = sleep
        #: Escrituras `<dominio> <verbo>` que se ejecutan apenas el cerebro las propone, sin
        #: confirmación (`AssistantSettings.auto_execute`); el resto sigue pidiendo el botón.
        self._auto_execute = tuple(auto_execute)
        #: Resume lo viejo de una conversación larga. Sin él, lo viejo se descarta.
        self._summarizer = summarizer
        #: Cuando el usuario viene mandando fotos de a una y aún no dijo qué quiere, cuánto
        #: silencio se espera antes de empezar a leerlas (0 = no esperar).
        self._series_wait_s = series_wait_s
        #: Una foto sin texto: cuánto se espera (desde que llegó) antes de RESPONDER, por si
        #: viene otra o la instrucción. El cerebro trabaja mientras tanto (0 = no esperar).
        self._photo_grace_s = photo_grace_s

    async def warmup(self) -> None:
        """Dejar la transcripción lista al arrancar (el modelo local se carga/baja acá, no en la
        primera nota de voz). Nunca tumba el bot: si no va a poder, lo deja dicho en el log."""
        try:
            await self._stt.warmup()
        except SttError as e:
            _log.warning("assistant.stt.warmup_failed", provider=self._stt.name, error=str(e))
        except Exception as e:  # red caída al bajar el modelo, disco lleno…
            _log.warning(
                "assistant.stt.warmup_failed",
                provider=self._stt.name,
                error=f"{type(e).__name__}: {e}",
            )

    async def handle(self, inc: Incoming, send: Sender, streamer: Streamer | None = None) -> None:
        if inc.user_id not in self._allowed:
            _log.warning("assistant.gateway.unauthorized", user_id=inc.user_id, chat_id=inc.chat_id)
            await send(
                Outgoing(
                    f"No estás en la lista de usuarios autorizados. Tu id de Telegram es "
                    f"{inc.user_id}: agregalo a MEMEX_ASSISTANT_ALLOWED_USER_IDS para habilitarte."
                )
            )
            if inc.interruptible:
                _borrar([*inc.images, inc.audio])
            return
        session = self._sessions.get(inc.chat_id, canal=inc.channel, user_id=inc.owner)
        if inc.kind == "callback":
            async with session.lock:
                await self._handle_callback(session, inc.callback_data or "", send)
            return
        if inc.kind == "text":
            cmd = comandos.parse(inc.text)
            if cmd is not None:
                await self._command(session, cmd[0], cmd[1], inc, send, streamer)
                return
            if session.pending_sets:
                # «sí» / «no» escritos van a la propuesta MÁS RECIENTE; cada botón, a la suya.
                # No reemplazan un turno en curso: esperan su lugar.
                decision = parse_confirmation(inc.text)
                if decision is not None:
                    async with session.lock:
                        if decision == "yes":
                            await self._execute_pending(session, send, None)
                        else:
                            await self._cancel_pending(session, send, None)
                    return
        if inc.interruptible:
            await self._handle_interruptible(session, _Entrada(inc, send, streamer))
            return
        async with session.lock:
            carga = await self._resolver(inc, send)
            if carga is not None:
                await self._turn(session, carga, inc, send, streamer)

    def conversacion_actual(self, chat_id: int, *, canal: str, user_id: int) -> int | None:
        """La conversación guardada en la que está el chat (None si es nueva y aún sin mensajes).
        La usa la app para marcarla en su lista."""
        return self._sessions.get(chat_id, canal=canal, user_id=user_id).session_id

    async def _handle_interruptible(self, session: ChatSession, entrada: _Entrada) -> None:
        """Canal que entrega sin esperar (Telegram): lo que llega entra a la bandeja del chat y,
        si el cerebro estaba trabajando, ese turno se corta para responder todo junto. Quien
        consigue el lock atiende la bandeja ENTERA; los demás la encuentran vacía y se van."""
        session.inbox.append(entrada)
        session.last_input_at = asyncio.get_running_loop().time()
        session.news.set()
        active = session.active
        if active is not None and not active.task.done():
            active.superseded = True
            active.task.cancel()
        async with session.lock:
            if not session.inbox:
                return
            carga = session.carry or Carga()
            # Hubo un turno cortado: el usuario está mandando cosas de a una (una racha).
            en_racha = session.carry is not None
            session.carry = None
            done = False
            ultima = entrada
            try:
                while True:
                    lote: list[_Entrada] = list(session.inbox)
                    session.inbox.clear()
                    session.news.clear()
                    for e in lote:
                        parte = await self._resolver(e.inc, e.send)
                        if e.inc.audio is not None:
                            _borrar([e.inc.audio])  # ya transcrito (o fallido): no hace falta más
                        if parte is not None:
                            carga.sumar(parte)
                    if lote:
                        ultima = lote[-1]
                    # Racha de fotos que todavía no trae instrucción: en vez de arrancar (y
                    # volver a cortar) con cada foto, se espera a que la racha termine o a que
                    # llegue el texto. Fotos sueltas cada ~15 s reiniciaban el cerebro siete
                    # veces (2026-11-13).
                    if not (
                        en_racha and self._series_wait_s > 0 and carga.imagenes and not carga.texto
                    ):
                        break
                    session.esperando_racha = True
                    try:
                        await asyncio.wait_for(session.news.wait(), timeout=self._series_wait_s)
                    except TimeoutError:
                        break
                    finally:
                        session.esperando_racha = False
                    if session.detener:
                        session.detener = False
                        session.racha_avisada = False
                        done = True
                        await self._aviso(ultima.streamer, ultima.send, _DETENIDO)
                        return
                if carga:
                    done = await self._turn(
                        session, carga, ultima.inc, ultima.send, ultima.streamer
                    )
                else:
                    done = True
            finally:
                # Un turno reemplazado deja su carga (con sus archivos) para el que lo reemplaza.
                if done or session.carry is not carga:
                    _borrar(carga.imagenes)

    async def _resolver(self, inc: Incoming, send: Sender) -> Carga | None:
        """Una entrada → su carga: el audio transcrito, el texto y las imágenes. None si no hay
        nada que atender (y el usuario ya quedó avisado)."""
        textos: list[str] = []
        dictados: list[str] = []
        if inc.kind == "voice":
            if inc.audio is None:
                await send(Outgoing("Recibí un audio vacío."))
                return None
            try:
                transcript = await self._stt.transcribe(inc.audio)
            except SttError as e:
                # Queda en el log: un audio que falla sin rastro es invisible para quien opera
                # (pasó un mes entero, 2026-09-15 → 10-16, sin que nadie lo viera).
                _log.warning("assistant.gateway.stt_failed", chat_id=inc.chat_id, error=str(e))
                await send(Outgoing(f"No pude transcribir el audio: {e}"))
                return None
            if not transcript:
                _log.warning("assistant.gateway.stt_empty", chat_id=inc.chat_id)
                await send(Outgoing("No entendí nada en el audio (transcripción vacía)."))
                return None
            textos.append(transcript)
            dictados.append(transcript)
        if inc.text.strip():
            textos.append(inc.text.strip())
        carga = Carga(
            textos=textos,
            imagenes=list(inc.images),
            dictados=dictados,
            contexto=inc.context.strip(),
            vistas=inc.views,
        )
        if not carga:
            await send(Outgoing("Mandame texto, una nota de voz o una foto."))
            return None
        return carga

    # ------------------------------------------------------------------ comandos
    async def _command(
        self,
        session: ChatSession,
        cmd: str,
        arg: str,
        inc: Incoming,
        send: Sender,
        streamer: Streamer | None,
    ) -> None:
        if cmd == "":
            await send(Outgoing(f"No conozco /{arg}. /ayuda lista los comandos."))
            return
        if cmd == "ayuda":
            await send(Outgoing(comandos.AYUDA))
            return
        if cmd == "parar":
            if not self._parar(session):
                await send(Outgoing("No hay nada corriendo."))
            return
        if cmd == "nuevo":
            self._parar(session, quiet=True)
        async with session.lock:
            if cmd == "nuevo":
                session.nueva(arg)
                titulo = f" «{session.title}»" if session.title else ""
                await send(
                    Outgoing(
                        f"Conversación nueva{titulo}. No recuerdo lo anterior de este chat; "
                        "sigue guardado (/sesiones para verlo, /retomar para volver)."
                    )
                )
            elif cmd == "cancelar":
                await self._cancel_pending(session, send, None)
            elif cmd == "estado":
                await send(Outgoing(self._estado(session)))
            elif cmd == "titulo":
                await send(Outgoing(self._titulo(session, arg)))
            elif cmd == "sesiones":
                await send(Outgoing(self._sesiones(session)))
            elif cmd == "retomar":
                await send(Outgoing(self._retomar(session, arg)))
            elif cmd == "deshacer":
                dicho = session.deshacer()
                await send(
                    Outgoing(
                        f"Saqué del contexto el último intercambio («{_corto(dicho)}»). Lo que "
                        "ya se haya ejecutado sigue hecho."
                        if dicho is not None
                        else "No hay nada que deshacer en esta conversación."
                    )
                )
            elif cmd == "compactar":
                await send(Outgoing(await self._compactar(session, keep=2, forzado=True)))
            elif cmd == "reintentar":
                texto = session.last_text
                if texto is None:
                    await send(
                        Outgoing(
                            "No tengo qué repetir: no hay un mensaje anterior, o traía fotos "
                            "que ya no conservo (mandalas de nuevo)."
                        )
                    )
                    return
                session.deshacer()
                carga = Carga(textos=[texto], contexto=inc.context.strip(), vistas=inc.views)
                await self._turn(session, carga, inc, send, streamer)

    def _parar(self, session: ChatSession, *, quiet: bool = False) -> bool:
        """Corta el turno en curso y descarta lo que esperaba detrás. True si había algo."""
        habia = False
        active = session.active
        if active is not None and not active.task.done():
            active.stopped = True
            active.quiet = quiet
            active.task.cancel()
            habia = True
        if session.esperando_racha:
            # Nadie trabaja todavía: hay una racha de fotos esperando a completarse. Se la suelta.
            session.detener = True
            session.news.set()
            habia = True
        for e in list(session.inbox):
            if e.inc.interruptible:
                _borrar([*e.inc.images, e.inc.audio])
            habia = True
        session.inbox.clear()
        if session.carry is not None:
            _borrar(session.carry.imagenes)
            session.carry = None
        return habia

    def _estado(self, session: ChatSession) -> str:
        titulo = f"«{session.title}»" if session.title else "sin título todavía"
        lineas = [f"Conversación: {titulo}."]
        resumen = " más un resumen de lo anterior" if session.summary else ""
        lineas.append(f"Recuerdo {session.turnos} intercambio(s) textuales{resumen}.")
        if session.pending_sets:
            lineas.append(
                f"Propuestas sin confirmar: {len(session.pending_sets)} "
                f"({len(session.pending)} cambio(s))."
            )
        activo = session.active is not None and not session.active.task.done()
        lineas.append("Ahora mismo estoy trabajando en tu último mensaje." if activo else "")
        lineas.append("/nuevo empieza de cero; /sesiones muestra las anteriores.")
        return "\n".join(x for x in lineas if x)

    def _titulo(self, session: ChatSession, arg: str) -> str:
        if not arg:
            return (
                f"Esta conversación se llama «{session.title}»."
                if session.title
                else "Esta conversación todavía no tiene título. /titulo <nombre> se lo pone."
            )
        session.title = arg[: sesiones.TITLE_MAX]
        if session.persist:
            sid = session.asegurar()
            if sid is not None:
                try:
                    sesiones.renombrar(sid, session.title)
                except Exception as e:
                    _log.warning("assistant.gateway.rename_failed", error=str(e)[:200])
        return f"Listo: la conversación ahora se llama «{session.title}»."

    def _lista(self, session: ChatSession) -> list[sesiones.Conversacion]:
        if not session.persist:
            return []
        try:
            return sesiones.listar(session.canal, session.chat_id)
        except Exception as e:
            _log.warning("assistant.gateway.list_failed", error=str(e)[:200])
            return []

    def _sesiones(self, session: ChatSession) -> str:
        lista = self._lista(session)
        lineas: list[str] = []
        if session.session_id is None:
            lineas.append("● (conversación nueva, todavía sin mensajes)")
        for i, c in enumerate(lista, start=1):
            marca = "● " if c.id == session.session_id else ""
            nombre = c.title or "sin título"
            lineas.append(
                f"{i}. {marca}{nombre} — {c.turnos} intercambio(s) — {_cuando(c.last_active_at)}"
            )
        if not lista:
            return "No hay conversaciones anteriores guardadas."
        return (
            "Conversaciones de este chat (● = la actual):\n"
            + "\n".join(lineas)
            + "\n\nPara volver a una: /retomar <número> o /retomar <parte del título>."
        )

    def _retomar(self, session: ChatSession, arg: str) -> str:
        lista = self._lista(session)
        if not lista:
            return "No hay conversaciones anteriores guardadas."
        if not arg:
            return self._sesiones(session)
        elegida: sesiones.Conversacion | None = None
        if arg.startswith("id:") and arg[3:].isdigit():
            # La app elige de su lista por identificador (el orden puede haber cambiado).
            elegida = next((c for c in lista if c.id == int(arg[3:])), None)
        elif arg.isdigit():
            idx = int(arg) - 1
            elegida = lista[idx] if 0 <= idx < len(lista) else None
        else:
            needle = arg.lower()
            elegida = next((c for c in lista if needle in c.title.lower()), None)
        if elegida is None:
            return f"No encontré una conversación para «{arg}». /sesiones las lista."
        if elegida.id == session.session_id:
            return "Ya estás en esa conversación."
        session.cargar(elegida)
        try:
            sesiones.tocar(elegida.id)
        except Exception as e:
            _log.warning("assistant.gateway.touch_failed", error=str(e)[:200])
        nombre = f"«{elegida.title}»" if elegida.title else "la conversación"
        ultimo = next((m.texto for m in reversed(session.history) if m.rol == "asistente"), "")
        cola = f"\n\nLo último que te dije: «{_corto(ultimo, 300)}»" if ultimo else ""
        return f"Retomé {nombre} ({elegida.turnos} intercambio(s)).{cola}"

    async def _compactar(self, session: ChatSession, *, keep: int | None, forzado: bool) -> str:
        """Resume lo viejo y deja lo reciente textual. Sin resumidor (cerebro sin esa capacidad)
        o si el resumen falla: en automático lo viejo se descarta (como antes del resumen, para
        que el contexto no crezca sin fin); a pedido no se toca nada."""
        viejos, recientes = session.para_compactar(keep)
        if not viejos:
            return "Todavía no hay nada para compactar."
        summary: str | None = None
        if self._summarizer is not None:
            try:
                summary = (
                    await self._summarizer(session.summary, [(m.rol, m.texto) for m in viejos])
                ).strip()
            except Exception as e:
                _log.warning("assistant.gateway.summary_failed", error=f"{type(e).__name__}: {e}")
        if not summary:
            if forzado:
                return "No pude resumir ahora; la conversación queda como estaba."
            summary = session.summary  # se conserva el resumen anterior; lo viejo se descarta
        n = sum(1 for m in viejos if m.rol == "usuario")
        session.compactar(summary, recientes, viejos)
        _log.info(
            "assistant.gateway.compacted",
            chat_id=session.chat_id,
            turns=n,
            kept=session.turnos,
            summary_chars=len(summary),
        )
        return f"Resumí {n} intercambio(s); quedan {session.turnos} textuales."

    # ------------------------------------------------------------------ confirmación
    async def _handle_callback(self, session: ChatSession, data: str, send: Sender) -> None:
        """`memex:confirm:<token>` / `memex:cancel:<token>`: cada botón actúa sobre SU propuesta.
        Sin token (botones viejos, /cancel) actúa sobre la más reciente."""
        if data.startswith(CONFIRM):
            await self._execute_pending(session, send, _token(data, CONFIRM))
        elif data.startswith(CANCEL):
            await self._cancel_pending(session, send, _token(data, CANCEL))
        elif data.startswith(CHAT_NUEVO):
            await self._chat_nuevo(data[len(CHAT_NUEVO) :], send)
        else:
            await send(Outgoing("Botón desconocido."))

    async def _chat_nuevo(self, rest: str, send: Sender) -> None:
        """`<id>:<decisión>` del aviso de grupo nuevo → registrar (o no) ese grupo."""
        ident, _, decision = rest.partition(":")
        if not ident.isdigit() or not decision:
            await send(Outgoing("Botón desconocido."))
            return
        try:
            texto = await self._chat_decider(int(ident), decision)
        except Exception as e:  # API caído: que el usuario sepa que no quedó
            _log.warning("assistant.gateway.chat_nuevo_failed", error=str(e)[:300])
            texto = "No pude registrar la decisión; prueba de nuevo desde Avisos en la app."
        await send(Outgoing(texto))

    async def _cancel_pending(self, session: ChatSession, send: Sender, token: str | None) -> None:
        commands = session.take_pending(token)
        n = len(commands or [])
        session.add("asistente", "(el usuario canceló las escrituras propuestas)")
        await send(
            Outgoing(f"Cancelado: {n} comando(s) descartado(s)." if n else "Nada que cancelar.")
        )

    async def _execute_pending(self, session: ChatSession, send: Sender, token: str | None) -> None:
        ps = session.take_pending_set(token)
        if ps is None:
            await send(Outgoing("No hay nada pendiente de confirmar."))
            return
        blocks = await self._execute(session, ps.commands, turn_id=ps.turn_id)
        await send(Outgoing("\n\n".join(blocks) if blocks else "Nada que ejecutar."))

    async def _execute(
        self, session: ChatSession, commands: Sequence[str], *, turn_id: int | None = None
    ) -> list[str]:
        """Corre los comandos por el executor y devuelve un bloque de texto por comando, para
        una PERSONA: `✓` + qué se hizo en palabras (`describe`) + la salida del CLI sin códigos
        internos (`plain_detail`; se le quita `--json`, que el modelo pide por costumbre). El
        comando exacto queda en el log y en el historial del chat, no en la pantalla."""
        blocks: list[str] = []
        nombres = nombres_de(commands, session.user_id)
        for cmd in commands:
            # En el chat va lo que se hizo, en palabras; el comando exacto queda en el log.
            que = describe(cmd, nombres)
            try:
                res = await self._executor.run(
                    for_humans(cmd), origen=f"asistente:{turn_id}" if turn_id else None
                )
            except CommandRejected as e:
                blocks.append(f"✗ {que}\n  no se ejecutó: {e}")
                session.add("asistente", f"(rechacé ejecutar `{cmd}`: {e})", turn_id)
                _log.warning("assistant.gateway.rejected", command=cmd[:300], error=str(e))
                continue
            mark = "✓" if res.ok else "✗"
            detail = plain_detail(res.output) if res.ok else failure_detail(res.output)
            blocks.append(f"{mark} {que}" + (f"\n  {detail}" if detail else ""))
            turnos.ejecutados(turn_id, [(cmd, res.exit_code, res.output)])
            session.add(
                "asistente",
                f"(ejecuté `{cmd}` → exit {res.exit_code}: {res.output[:300]})",
                turn_id,
            )
            _log.info(
                "assistant.gateway.executed",
                command=cmd[:300],
                exit_code=res.exit_code,
                output=res.output[:500],
            )
        return blocks

    # ------------------------------------------------------------------ turno
    async def _turn(
        self,
        session: ChatSession,
        carga: Carga,
        inc: Incoming,
        send: Sender,
        streamer: Streamer | None,
    ) -> bool:
        """Un turno del cerebro sobre `carga`. Devuelve False si otro mensaje lo reemplazó (la
        carga queda en `session.carry` para sumarse a ese mensaje); True en cualquier otro caso."""
        # Un pedido nuevo NO descarta lo pendiente: cada propuesta sigue viva con sus botones
        # (hasta MAX_PENDING_SETS); el cerebro las ve como pendientes y no las vuelve a proponer.
        prefix = "".join(f"🎙️ «{d}»\n\n" for d in carga.dictados)
        text = carga.texto
        n_img = len(carga.imagenes)
        if n_img and not text:
            text = _FOTO_SOLA if n_img == 1 else _FOTOS_SOLAS.format(n=n_img)
        kind: Kind = "photo" if n_img else ("voice" if carga.dictados else "text")
        shown = text if not n_img else f"[foto] {text}" if n_img == 1 else f"[{n_img} fotos] {text}"
        if carga.contexto:
            # Queda en el historial también: el turno siguiente («y el otro también») lo
            # necesita aunque el usuario ya haya cambiado de pantalla.
            text = f"{text}\n\n[En la app, el usuario está viendo: {carga.contexto}]"
            shown = f"{shown}\n\n[En la app, el usuario estaba viendo: {carga.contexto}]"
        if carga.vistas:
            text = f"{text}\n\n{PISTA_VISTAS}"
        if carga.texto:
            conocidos = nombres_en(carga.contexto)
            if self._known_names is not None:
                extra = await asyncio.to_thread(self._known_names, session.user_id)
                conocidos += [n for n in extra if n not in conocidos]
            aviso = texto_pistas(carga.texto, conocidos)
            if aviso:
                _log.info("assistant.gateway.pistas", chars=len(aviso))
                text = f"{text}\n\n{aviso}"
        on_text: Callable[[str], Awaitable[None]] | None = None
        if streamer is not None:
            live = streamer

            async def _on_text(partial: str) -> None:
                await live.update(prefix + partial)

            on_text = _on_text
        req = TurnRequest(
            text=text,
            images=list(carga.imagenes),
            history=session.snapshot(),
            pending=tuple(session.pending),
            auto_execute=self._auto_execute,
            on_text=on_text,
            dictado=bool(carga.dictados),
        )
        active = TurnoActivo(
            task=asyncio.ensure_future(self._run_with_wait(req, send)), carga=carga
        )
        session.active = active
        try:
            result = await active.task
        except asyncio.CancelledError:
            if active.stopped:
                session.racha_avisada = False
                await self._aviso(streamer, send, _DETENIDO, solo_parcial=active.quiet)
                _log.info("assistant.gateway.stopped", chat_id=session.chat_id)
                return True
            if active.superseded:
                session.carry = carga
                # El aviso va una sola vez por racha: ocho fotos no son ocho avisos.
                await self._aviso(streamer, send, _SUMADO, solo_parcial=session.racha_avisada)
                session.racha_avisada = True
                _log.info("assistant.gateway.superseded", chat_id=session.chat_id, images=n_img)
                return False
            active.task.cancel()  # se cancela el canal entero (apagado): que el cerebro pare
            raise
        finally:
            if session.active is active:
                session.active = None
        if result is None:
            session.racha_avisada = False
            return True
        # Fotos sin texto: antes de responder se le da un respiro al usuario, que quizá
        # viene mandando más o está por escribir qué quiere. El cerebro ya trabajó mientras
        # tanto, así que una foto sola no tarda más que antes; si llega algo, esta respuesta
        # se descarta y se responde todo junto. Sin esto, con un lector rápido cada foto de
        # una racha tenía su propia respuesta.
        if (
            inc.interruptible
            and n_img
            and not carga.texto
            and self._photo_grace_s > 0
            and await self._llego_algo(session, self._photo_grace_s)
        ):
            if session.detener:
                session.detener = False
                session.racha_avisada = False
                await self._aviso(streamer, send, _DETENIDO)
                return True
            session.carry = carga
            await self._aviso(streamer, send, _SUMADO, solo_parcial=session.racha_avisada)
            session.racha_avisada = True
            _log.info("assistant.gateway.superseded", chat_id=session.chat_id, images=n_img)
            return False
        session.racha_avisada = False
        auto = [c for c in result.proposed_commands if matches_prefix(c, self._auto_execute)]
        to_confirm = [c for c in result.proposed_commands if c not in auto]
        _log.info(
            "assistant.gateway.turn",
            chat_id=session.chat_id,
            kind=kind,
            images=n_img,
            text=text[:2000],
            reply=result.reply[:4000],
            commands=[c for c, _ in result.commands][:8],
            proposed=to_confirm[:8],
            auto=auto[:4],
        )
        # Con algo por confirmar, el mensaje es la lista (2026-11-17, «es mucho texto»: la prosa
        # contaba lo mismo que la lista, y pedirle al modelo que no lo hiciera no alcanzó). De
        # la prosa queda solo lo que marcó como faltante; con fotos va entera, porque dice qué
        # leyó de cada una.
        reply = result.reply or ""
        if to_confirm and not n_img:
            reply = _solo_avisos(reply)
        if to_confirm and _solo_anuncia(reply):
            reply = ""
        lista = ""
        if to_confirm:
            # Lo que se va a hacer, en palabras; los comandos exactos ya están en el log de arriba.
            nombres = nombres_de(to_confirm, session.user_id)
            lista = "Para confirmar:\n" + "\n".join(
                f"  • {describe(c, nombres)}" for c in to_confirm
            )
        # El turno queda guardado (qué se dijo, con qué pantalla, qué se propuso) dentro de su
        # conversación; lo que se ejecute desde él lleva su origen. Se guarda lo que el usuario
        # vio: al reabrir la conversación tiene que leer lo mismo.
        visto = "\n\n".join(parte for parte in (reply, lista) if parte)
        session_id = session.asegurar()
        turn_id = turnos.guardar(
            user_id=inc.owner,
            chat_id=session.chat_id,
            canal=inc.channel,
            kind=kind,
            texto=shown,
            contexto=carga.contexto,
            respuesta=visto or result.reply or "",
            propuestos=[*auto, *to_confirm],
            session_id=session_id,
            notas=result.notes,
        )
        session.add("usuario", shown, turn_id)
        session.add("asistente", result.reply, turn_id)
        if result.notes:
            # Lo que el cerebro identificó (ids, nombres): el modelo lo ve en el próximo
            # turno, el usuario no.
            session.add("asistente", sesiones.nota_interna(result.notes), turn_id)
        session.last_text = None if n_img else carga.texto
        if not session.title:
            session.title = sesiones.titulo_de(carga.texto or shown)
        if session_id is not None:
            try:
                sesiones.tocar(session_id, title_if_empty=session.title)
            except Exception as e:
                _log.warning("assistant.gateway.touch_failed", error=str(e)[:200])
        out = prefix + (reply or ("" if to_confirm else "(sin respuesta)"))
        if auto:
            # Escrituras de la lista `auto_execute`: se corren ya y se muestra el resultado.
            out += "\n\n" + "\n\n".join(await self._execute(session, auto, turn_id=turn_id))
        buttons: list[tuple[str, str]] = []
        if to_confirm:
            token = session.add_pending(to_confirm, turn_id)
            out = out.rstrip()
            out += ("\n\n" if out else "") + lista
            buttons = [("✅ Confirmar", f"{CONFIRM}:{token}"), ("❌ Cancelar", f"{CANCEL}:{token}")]
        if result.unconfirmed_writes:
            out += "\n\n⚠️ El agente ejecutó escrituras sin pedir confirmación:\n" + "\n".join(
                f"  {c}" for c in result.unconfirmed_writes
            )
        if result.failed_commands:
            out += f"\n\n(nota: {len(result.failed_commands)} comando(s) del agente fallaron)"
        views = (
            vistas_de(result.commands, propuso_cambios=bool(to_confirm or auto))
            if carga.vistas
            else []
        )
        final = Outgoing(out, buttons, views)
        if not (streamer is not None and await streamer.finish(final)):
            await send(final)
        if session.necesita_compactar():
            await self._compactar(session, keep=None, forzado=False)
        return True

    @staticmethod
    async def _llego_algo(session: ChatSession, grace_s: float) -> bool:
        """Espera hasta `grace_s` segundos desde la última entrada del usuario. True si en ese
        lapso llegó otra entrada (o un `/parar`)."""
        if session.inbox or session.detener:
            return True
        restante = session.last_input_at + grace_s - asyncio.get_running_loop().time()
        if restante <= 0:
            return False
        session.news.clear()
        session.esperando_racha = True
        try:
            await asyncio.wait_for(session.news.wait(), timeout=restante)
        except TimeoutError:
            return False
        finally:
            session.esperando_racha = False
        return bool(session.inbox) or session.detener

    @staticmethod
    async def _aviso(
        streamer: Streamer | None, send: Sender, texto: str, *, solo_parcial: bool = False
    ) -> None:
        """Un aviso corto cuando el turno se corta: reemplaza lo parcial ya pintado, o va como
        mensaje nuevo (salvo `solo_parcial`: ahí solo se limpia lo que había a medias).
        Cosmético: nunca rompe el turno que sigue."""
        try:
            abort = getattr(streamer, "abort", None)
            if abort is not None and await abort(texto):
                return
            if not solo_parcial:
                await send(Outgoing(texto))
        except Exception as e:
            _log.warning("assistant.gateway.notice_failed", error=str(e)[:200])

    async def _run_with_wait(self, req: TurnRequest, send: Sender) -> TurnResult | None:
        waited = 0.0
        attempts = 0
        while True:
            try:
                return await self._brain.run(req)
            except CodexBusyError as e:
                if waited >= self._wait_max_s:
                    await send(
                        Outgoing(
                            "codex sigue sin cuota después de "
                            f"{waited / 3600:.1f} h; volvé a mandar el mensaje más tarde."
                        )
                    )
                    _log.error("assistant.gateway.wait_exhausted", waited_s=int(waited))
                    return None
                if attempts == 0:
                    await send(
                        Outgoing(
                            "codex está en cuota u ocupado. Sigo intentando cada "
                            f"{self._wait_s / 60:.0f} min (hasta {self._wait_max_s / 3600:.0f} h) "
                            "y te respondo cuando salga."
                        )
                    )
                _log.warning(
                    "assistant.gateway.waiting",
                    reason=(e.body or str(e))[:200],
                    waited_s=int(waited),
                )
                attempts += 1
                await self._sleep(self._wait_s)
                waited += self._wait_s
            except CodexUnavailableError as e:
                await send(
                    Outgoing(
                        "codex no está disponible (sesión/modelo): hace falta intervenir.\n"
                        f"{(e.body or str(e))[:300]}"
                    )
                )
                return None
            except CodexError as e:
                await send(Outgoing(f"El turno falló: {e}"))
                return None
            except LLMQuotaError as e:
                await send(
                    Outgoing(
                        "El proveedor del cerebro no tiene saldo o cuota: hace falta "
                        f"intervenir.\n{(e.body or str(e))[:300]}"
                    )
                )
                return None
            except LLMError as e:
                await send(Outgoing(f"El turno falló: {e}"))
                return None


_PANTALLA = "\n\n[En la app, el usuario estaba viendo:"
_CON_FOTOS_RE = re.compile(r"\[(?:foto|(\d+) fotos)\] ")


def lo_que_dijo(guardado: str) -> tuple[str, int]:
    """Del texto guardado de un turno (`[3 fotos] …`, más lo que había en pantalla) a lo que el
    usuario escribió y cuántas fotos traía: sirve para volver a pintar una conversación."""
    texto = guardado.split(_PANTALLA, 1)[0]
    m = _CON_FOTOS_RE.match(texto)
    if m is None:
        return texto, 0
    n = int(m.group(1) or 1)
    texto = texto[m.end() :]
    if texto in (_FOTO_SOLA, _FOTOS_SOLAS.format(n=n)):
        texto = ""  # no dijo nada: es la consigna que se le pone a una foto sin texto
    return texto, n


def _corto(texto: str | None, n: int = 80) -> str:
    plano = " ".join((texto or "").split())
    return plano if len(plano) <= n else plano[: n - 1].rstrip() + "…"
