"""Estado por chat: la conversación (lo que el modelo ve), las escrituras pendientes de
confirmación, lo que el usuario mandó y aún no tiene respuesta, y un lock para atender un turno a
la vez por chat.

La conversación NO se corta sola (ni por tiempo ni por cantidad): dura hasta que el dueño abre
otra. Se guarda en la base (`sesiones`) y se rehidrata al primer mensaje tras un reinicio. Cuando
crece, lo viejo se RESUME y lo reciente queda textual (`para_compactar` / `compactar`). Las
propuestas pendientes y la bandeja de entrada sí viven solo en memoria.
"""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from memex.assistant import sesiones
from memex.logging import get_logger

_log = get_logger("memex.assistant.session")

_YES = frozenset(
    {
        "si",
        "sí",
        "s",
        "ok",
        "okay",
        "dale",
        "confirmo",
        "confirmar",
        "confirma",
        "hazlo",
        "hacelo",
        "listo",
        "va",
        "yes",
        "y",
        "correcto",
        "adelante",
        "ejecuta",
        "ejecutá",
        "ejecutalo",
    }
)
_NO = frozenset({"no", "n", "cancelar", "cancela", "cancelá", "nel", "nop", "olvidalo", "olvídalo"})


def parse_confirmation(text: str) -> Literal["yes", "no"] | None:
    """«sí» / «dale» / «no» / «cancelar» (solo mensajes cortos: «sí, pero…» NO es confirmación)."""
    words = [w.strip(".,!¡¿?") for w in text.strip().lower().split()]
    if not words or len(words) > 2:
        return None
    if all(w in _YES for w in words):
        return "yes"
    if all(w in _NO for w in words):
        return "no"
    return None


#: Cuántas propuestas sin confirmar se recuerdan por chat. Cada una tiene sus botones; la más
#: vieja se descarta cuando entra una nueva de más.
MAX_PENDING_SETS = 5

Rol = Literal["usuario", "asistente"]


@dataclass
class PendingSet:
    """Las escrituras propuestas en UN turno, con el token que llevan sus botones. Antes había una
    sola lista por chat y cada turno la pisaba: dos fotos seguidas → el «Confirmar» de la primera
    ejecutaba la segunda y el de la segunda no encontraba nada (2026-09-17)."""

    token: str
    commands: list[str]
    #: El turno guardado que las propuso (`assistant_turns`): al confirmarlas, lo que se
    #: crea lleva ese origen.
    turn_id: int | None = None


@dataclass
class Mensaje:
    rol: Rol
    texto: str
    #: Turno guardado al que pertenece (para saber hasta dónde llega un resumen).
    turn_id: int | None = None


@dataclass
class Carga:
    """Lo que el usuario mandó y todavía no tiene respuesta, ya resuelto: textos (lo dictado ya
    transcrito) e imágenes. Varias entradas se suman en una sola carga: una ráfaga de fotos y la
    instrucción que llega después se responden juntas."""

    textos: list[str] = field(default_factory=list)
    imagenes: list[Path] = field(default_factory=list)
    #: Transcripciones de notas de voz (se le muestran al usuario antes de la respuesta).
    dictados: list[str] = field(default_factory=list)
    contexto: str = ""
    vistas: bool = False

    def __bool__(self) -> bool:
        return bool(self.textos or self.imagenes)

    @property
    def texto(self) -> str:
        return "\n".join(t for t in self.textos if t.strip()).strip()

    def sumar(self, otra: Carga) -> None:
        self.textos += otra.textos
        self.imagenes += otra.imagenes
        self.dictados += otra.dictados
        self.contexto = otra.contexto or self.contexto
        self.vistas = self.vistas or otra.vistas


@dataclass
class TurnoActivo:
    """El turno que el cerebro está resolviendo ahora. Si llega otro mensaje del usuario se lo
    reemplaza (`superseded`): se cancela y su carga se suma a la del mensaje nuevo. `/parar` lo
    detiene sin más (`stopped`)."""

    task: asyncio.Task[Any]
    carga: Carga
    superseded: bool = False
    stopped: bool = False
    #: Detenido sin avisar en el chat (lo corta un `/nuevo`, que ya responde lo suyo).
    quiet: bool = False


@dataclass
class ChatSession:
    chat_id: int
    canal: str = "telegram"
    user_id: int = 1
    #: Turnos que quedan TEXTUALES después de compactar.
    keep_turns: int = 8
    #: Se compacta al pasar de estos turnos o de estos caracteres de historial.
    compact_at_turns: int = 24
    max_chars: int = 30_000
    persist: bool = False
    session_id: int | None = None
    title: str = ""
    summary: str = ""
    history: list[Mensaje] = field(default_factory=list)
    pending_sets: list[PendingSet] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    #: Entradas del usuario que esperan su turno (se atienden juntas).
    inbox: list[Any] = field(default_factory=list)
    active: TurnoActivo | None = None
    #: Carga de un turno reemplazado, a la espera del mensaje que lo reemplazó.
    carry: Carga | None = None
    #: Lo último que dijo el usuario (para `/reintentar`); None si traía fotos (ya no están).
    last_text: str | None = None
    #: Cuándo llegó la última entrada del usuario (reloj del loop).
    last_input_at: float = 0.0
    #: Se enciende cada vez que entra algo a la bandeja (despierta a quien espera una racha).
    news: asyncio.Event = field(default_factory=asyncio.Event)
    #: Hay una racha de fotos esperando a completarse (nadie trabaja todavía).
    esperando_racha: bool = False
    #: `/parar` pidió soltar la racha que espera.
    detener: bool = False
    #: Ya se avisó en el chat que lo que llega se va sumando (un aviso por racha).
    racha_avisada: bool = False

    # ------------------------------------------------------------------ historial
    def add(self, role: Rol, text: str, turn_id: int | None = None) -> None:
        self.history.append(Mensaje(role, text, turn_id))

    def snapshot(self) -> list[tuple[str, str]]:
        """Lo que ve el modelo: el resumen de lo viejo (si hay) y después lo textual."""
        out: list[tuple[str, str]] = []
        if self.summary:
            out.append(
                ("asistente", f"(resumen de lo conversado antes en este chat)\n{self.summary}")
            )
        out += [(m.rol, m.texto) for m in self.history]
        return out

    @property
    def turnos(self) -> int:
        return sum(1 for m in self.history if m.rol == "usuario")

    @property
    def chars(self) -> int:
        return sum(len(m.texto) for m in self.history)

    def necesita_compactar(self) -> bool:
        return self.turnos > self.keep_turns and (
            self.turnos > self.compact_at_turns or self.chars > self.max_chars
        )

    def para_compactar(self, keep: int | None = None) -> tuple[list[Mensaje], list[Mensaje]]:
        """(lo viejo que se resume, lo reciente que queda textual): se conservan los últimos
        `keep` turnos completos."""
        keep = self.keep_turns if keep is None else keep
        starts = [i for i, m in enumerate(self.history) if m.rol == "usuario"]
        if len(starts) <= keep:
            return [], list(self.history)
        cut = starts[len(starts) - keep] if keep > 0 else len(self.history)
        return self.history[:cut], self.history[cut:]

    def compactar(self, summary: str, recientes: list[Mensaje], viejos: list[Mensaje]) -> None:
        self.summary = summary
        self.history = list(recientes)
        if self.persist and self.session_id is not None:
            upto = max((m.turn_id for m in viejos if m.turn_id is not None), default=None)
            _seguro(sesiones.guardar_resumen, self.session_id, summary, upto)

    def deshacer(self) -> str | None:
        """Saca el último intercambio (lo del usuario y todo lo que siguió). Devuelve lo que
        había dicho el usuario."""
        starts = [i for i, m in enumerate(self.history) if m.rol == "usuario"]
        if not starts:
            return None
        cut = starts[-1]
        dicho = self.history[cut].texto
        turn_id = self.history[cut].turn_id
        self.history = self.history[:cut]
        self.pending_sets = [
            ps for ps in self.pending_sets if turn_id is None or ps.turn_id != turn_id
        ]
        if self.persist and self.session_id is not None:
            _seguro(sesiones.deshacer_ultimo, self.session_id)
        return dicho

    # ------------------------------------------------------------------ conversación
    def asegurar(self) -> int | None:
        """La conversación guardada donde caen los turnos; se crea con el primero."""
        if self.persist and self.session_id is None:
            conv = _seguro(sesiones.crear, self.user_id, self.canal, self.chat_id, self.title)
            if conv is not None:
                self.session_id = conv.id
        return self.session_id

    def nueva(self, title: str = "") -> None:
        """Conversación en blanco: sin historial ni propuestas. La anterior queda guardada."""
        self.session_id = None
        self.title = title.strip()
        self.summary = ""
        self.history = []
        self.pending_sets = []
        self.last_text = None
        if self.persist and self.title:
            self.asegurar()  # con título, que exista ya (aparece en la lista aunque esté vacía)

    def cargar(self, conv: sesiones.Conversacion) -> None:
        """Pasa a una conversación guardada (retomar, o rehidratar tras un reinicio)."""
        self.session_id = conv.id
        self.title = conv.title
        self.summary = conv.summary
        filas = _seguro(sesiones.historial, conv.id, desde=conv.summary_upto) or []
        self.history = [
            Mensaje("asistente" if rol == "asistente" else "usuario", texto, tid)
            for rol, texto, tid in filas
        ]
        self.pending_sets = []
        ultimo = next((m.texto for m in reversed(self.history) if m.rol == "usuario"), None)
        # Lo que traía fotos no se puede repetir: los archivos ya no están.
        self.last_text = ultimo if ultimo is not None and not ultimo.startswith("[") else None

    # ------------------------------------------------------------------ propuestas
    @property
    def pending(self) -> list[str]:
        """Todo lo propuesto y sin confirmar, de la propuesta más vieja a la más nueva."""
        return [c for ps in self.pending_sets for c in ps.commands]

    def add_pending(self, commands: list[str], turn_id: int | None = None) -> str:
        token = secrets.token_hex(3)
        self.pending_sets.append(PendingSet(token, list(commands), turn_id))
        while len(self.pending_sets) > MAX_PENDING_SETS:
            self.pending_sets.pop(0)
        return token

    def take_pending(self, token: str | None = None) -> list[str] | None:
        """Saca (y devuelve) la propuesta del `token`; sin token, la más reciente. None si no
        hay."""
        ps = self.take_pending_set(token)
        return ps.commands if ps is not None else None

    def take_pending_set(self, token: str | None = None) -> PendingSet | None:
        idx = self._index(token)
        if idx is None:
            return None
        return self.pending_sets.pop(idx)

    def _index(self, token: str | None) -> int | None:
        if not self.pending_sets:
            return None
        if token is None:
            return len(self.pending_sets) - 1
        for i, ps in enumerate(self.pending_sets):
            if ps.token == token:
                return i
        return None


def _seguro(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Guardar la conversación nunca rompe el chat: si la base falla, sigue en memoria."""
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        _log.warning(
            "assistant.session.persist_failed",
            op=getattr(fn, "__name__", "?"),
            error=f"{type(e).__name__}: {e}"[:300],
        )
        return None


class SessionStore:
    """Una `ChatSession` por (canal, chat). Con `persist`, la primera vez que se pide un chat se
    rehidrata su conversación más reciente desde la base."""

    def __init__(
        self,
        *,
        keep_turns: int = 8,
        compact_at_turns: int = 24,
        max_chars: int = 30_000,
        persist: bool = False,
    ) -> None:
        self._keep_turns = keep_turns
        self._compact_at_turns = compact_at_turns
        self._max_chars = max_chars
        self._persist = persist
        self._sessions: dict[tuple[str, int], ChatSession] = {}

    def get(self, chat_id: int, *, canal: str = "telegram", user_id: int = 1) -> ChatSession:
        key = (canal, chat_id)
        session = self._sessions.get(key)
        if session is None:
            session = ChatSession(
                chat_id,
                canal=canal,
                user_id=user_id,
                keep_turns=self._keep_turns,
                compact_at_turns=self._compact_at_turns,
                max_chars=self._max_chars,
                persist=self._persist,
            )
            if self._persist:
                conv = _seguro(sesiones.actual, canal, chat_id)
                if conv is not None:
                    session.cargar(conv)
            self._sessions[key] = session
        return session
