"""Las conversaciones del asistente, guardadas (`assistant_sessions`).

Una conversación junta los turnos de un chat hasta que el dueño abre otra: se mantiene entre
reinicios del bot, se le puede poner título, listar y retomar. La ACTUAL de un chat es la de
actividad más reciente (abrir una nueva o retomar una vieja es darle la actividad más nueva).
Cuando el historial crece, lo viejo queda resumido en `summary` y lo reciente textual.

Todo es síncrono y corto (una consulta por llamada), como `turnos`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text

from memex.db import connection

#: Largo máximo del título (y de lo que se toma del primer mensaje para titular sola).
TITLE_MAX = 60


@dataclass(frozen=True)
class Conversacion:
    id: int
    title: str
    summary: str
    summary_upto: int | None
    started_at: datetime
    last_active_at: datetime
    turnos: int = 0


_COLS = "s.id, s.title, s.summary, s.summary_upto, s.started_at, s.last_active_at"
_TURNOS = (
    "(SELECT count(*) FROM assistant_turns t WHERE t.session_id = s.id AND t.undone_at IS NULL)"
)


def _row(r: Any) -> Conversacion:
    return Conversacion(
        id=int(r[0]),
        title=str(r[1] or ""),
        summary=str(r[2] or ""),
        summary_upto=int(r[3]) if r[3] is not None else None,
        started_at=r[4],
        last_active_at=r[5],
        turnos=int(r[6]) if len(r) > 6 else 0,
    )


def nota_interna(notas: str) -> str:
    """Cómo entran al historial las notas de un turno: a la vista del modelo, no del usuario."""
    return f"(notas internas de ese turno; el usuario no las ve)\n{notas.strip()}"


def titulo_de(texto: str) -> str:
    """Título a partir de lo primero que dijo el usuario: una línea, acotada."""
    plano = " ".join(texto.replace("[foto]", "").split())
    return plano if len(plano) <= TITLE_MAX else plano[: TITLE_MAX - 1].rstrip() + "…"


def actual(canal: str, chat_id: int) -> Conversacion | None:
    with connection() as conn:
        r = conn.execute(
            text(
                f"SELECT {_COLS}, {_TURNOS} FROM assistant_sessions s "
                "WHERE s.canal = :canal AND s.chat_id = :chat "
                "ORDER BY s.last_active_at DESC, s.id DESC LIMIT 1"
            ),
            {"canal": canal, "chat": chat_id},
        ).first()
    return _row(r) if r is not None else None


def crear(user_id: int, canal: str, chat_id: int, title: str = "") -> Conversacion:
    with connection() as conn:
        r = conn.execute(
            text(
                "INSERT INTO assistant_sessions AS s (user_id, canal, chat_id, title) "
                "VALUES (:u, :canal, :chat, :title) "
                f"RETURNING {_COLS}"
            ),
            {"u": user_id, "canal": canal, "chat": chat_id, "title": title.strip()[:TITLE_MAX]},
        ).one()
    return _row(r)


def tocar(session_id: int, *, title_if_empty: str = "") -> None:
    """Marca actividad ahora (la vuelve la actual de su chat) y, si no tenía título, se lo pone."""
    with connection() as conn:
        conn.execute(
            text(
                "UPDATE assistant_sessions SET last_active_at = NOW(), "
                "title = CASE WHEN title = '' THEN :title ELSE title END WHERE id = :id"
            ),
            {"id": session_id, "title": title_if_empty.strip()[:TITLE_MAX]},
        )


def renombrar(session_id: int, title: str) -> None:
    with connection() as conn:
        conn.execute(
            text("UPDATE assistant_sessions SET title = :title WHERE id = :id"),
            {"id": session_id, "title": title.strip()[:TITLE_MAX]},
        )


def listar(canal: str, chat_id: int, *, limit: int = 10) -> list[Conversacion]:
    """Las conversaciones del chat, la más reciente primero (la primera es la actual)."""
    with connection() as conn:
        rows = conn.execute(
            text(
                f"SELECT {_COLS}, {_TURNOS} FROM assistant_sessions s "
                "WHERE s.canal = :canal AND s.chat_id = :chat "
                "ORDER BY s.last_active_at DESC, s.id DESC LIMIT :n"
            ),
            {"canal": canal, "chat": chat_id, "n": limit},
        ).all()
    return [_row(r) for r in rows]


def historial(session_id: int, *, desde: int | None = None) -> list[tuple[str, str, int]]:
    """El historial textual de la conversación como (rol, texto, id del turno), lo más viejo
    primero: los turnos posteriores a `desde` (lo ya resumido queda afuera) que no se
    deshicieron, con lo que se ejecutó desde cada uno."""
    with connection() as conn:
        rows = conn.execute(
            text(
                "SELECT id, texto, respuesta, ejecutados, notas FROM assistant_turns "
                "WHERE session_id = :s AND undone_at IS NULL AND id > :desde ORDER BY id"
            ),
            {"s": session_id, "desde": desde or 0},
        ).all()
    out: list[tuple[str, str, int]] = []
    for tid, texto, respuesta, ejecutados, notas in rows:
        out.append(("usuario", str(texto), int(tid)))
        out.append(("asistente", str(respuesta), int(tid)))
        if notas:
            out.append(("asistente", nota_interna(str(notas)), int(tid)))
        for e in ejecutados or []:
            out.append(
                (
                    "asistente",
                    f"(ejecuté `{e.get('cmd', '')}` → exit {e.get('exit')}: "
                    f"{str(e.get('out', ''))[:300]})",
                    int(tid),
                )
            )
    return out


def ultimo_turno(session_id: int) -> int | None:
    with connection() as conn:
        tid = conn.execute(
            text("SELECT max(id) FROM assistant_turns WHERE session_id = :s AND undone_at IS NULL"),
            {"s": session_id},
        ).scalar()
    return int(tid) if tid is not None else None


def guardar_resumen(session_id: int, summary: str, upto: int | None) -> None:
    with connection() as conn:
        conn.execute(
            text(
                "UPDATE assistant_sessions SET summary = :summary, "
                "summary_upto = COALESCE(:upto, summary_upto) WHERE id = :id"
            ),
            {"id": session_id, "summary": summary, "upto": upto},
        )


def deshacer_ultimo(session_id: int) -> str | None:
    """Saca del contexto el último intercambio. Devuelve lo que había dicho el usuario, o None si
    no quedaba nada por deshacer."""
    with connection() as conn:
        r = conn.execute(
            text(
                "UPDATE assistant_turns SET undone_at = NOW() WHERE id = ("
                "  SELECT max(id) FROM assistant_turns "
                "  WHERE session_id = :s AND undone_at IS NULL"
                ") RETURNING texto"
            ),
            {"s": session_id},
        ).first()
    return str(r[0]) if r is not None else None


def turnos_para_mostrar(session_id: int, canal: str, chat_id: int) -> list[dict[str, Any]] | None:
    """Los intercambios de una conversación para pintarlos en pantalla (lo que dijo el usuario y
    lo que se le contestó; sin las notas internas). None si la conversación no es de ese chat."""
    with connection() as conn:
        dueno = conn.execute(
            text(
                "SELECT 1 FROM assistant_sessions "
                "WHERE id = :s AND canal = :canal AND chat_id = :chat"
            ),
            {"s": session_id, "canal": canal, "chat": chat_id},
        ).first()
        if dueno is None:
            return None
        rows = conn.execute(
            text(
                "SELECT kind, texto, respuesta, created_at FROM assistant_turns "
                "WHERE session_id = :s AND undone_at IS NULL ORDER BY id"
            ),
            {"s": session_id},
        ).all()
    return [
        {"kind": str(k), "texto": str(t), "respuesta": str(r), "cuando": c} for k, t, r, c in rows
    ]
