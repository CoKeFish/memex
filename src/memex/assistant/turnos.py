"""Los turnos del asistente, guardados (`assistant_turns`): qué se le dijo (transcripción incluida),
con qué pantalla, qué contestó, qué propuso y qué se ejecutó. Antes vivían solo en el log, y lo
creado desde un turno no decía de dónde venía. Guardar nunca rompe el chat: si la base falla, el
turno sigue y queda un aviso en el log.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from memex.core.localtime import LOCAL_TZ
from memex.db import connection
from memex.logging import get_logger

_log = get_logger("memex.assistant.turnos")

_MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def guardar(
    *,
    user_id: int,
    chat_id: int,
    canal: str,
    kind: str,
    texto: str,
    contexto: str = "",
    respuesta: str = "",
    propuestos: Sequence[str] = (),
    session_id: int | None = None,
    notas: str = "",
) -> int | None:
    """`user_id` es el usuario de MEMEX dueño de los datos, no el id del canal (el de Telegram
    no existe en `users`: con él, ningún turno de Telegram quedó guardado entre el 2026-10-19 y
    el 2026-11-13). `session_id` es la conversación a la que pertenece el turno."""
    try:
        with connection() as conn:
            return int(
                conn.execute(
                    text(
                        """
                        INSERT INTO assistant_turns
                          (user_id, chat_id, canal, kind, texto, contexto, respuesta, propuestos,
                           session_id, notas)
                        VALUES (:u, :c, :canal, :k, :t, :ctx, :r, CAST(:p AS JSONB), :s, :n)
                        RETURNING id
                        """
                    ),
                    {
                        "u": user_id,
                        "c": chat_id,
                        "canal": canal,
                        "k": kind,
                        "t": texto[:8000],
                        "ctx": contexto[:8000],
                        "r": respuesta[:8000],
                        "p": json.dumps(list(propuestos), ensure_ascii=False),
                        "s": session_id,
                        "n": notas[:8000],
                    },
                ).scalar_one()
            )
    except Exception as e:  # el chat no se cae por la bitácora
        _log.warning("assistant.turnos.guardar_fallo", error=f"{type(e).__name__}: {e}")
        return None


def ejecutados(turn_id: int | None, items: Iterable[tuple[str, int, str]]) -> None:
    """Suma al turno lo que se ejecutó: (comando, exit code, salida corta)."""
    rows = [{"cmd": c, "exit": code, "out": out[:500]} for c, code, out in items]
    if turn_id is None or not rows:
        return
    try:
        with connection() as conn:
            conn.execute(
                text(
                    "UPDATE assistant_turns SET ejecutados = ejecutados || CAST(:e AS JSONB) "
                    "WHERE id = :i"
                ),
                {"i": turn_id, "e": json.dumps(rows, ensure_ascii=False)},
            )
    except Exception as e:
        _log.warning("assistant.turnos.ejecutados_fallo", error=f"{type(e).__name__}: {e}")


def _fecha(dt: datetime) -> str:
    # Algunas tablas guardan la hora sin zona (en UTC): sin zona, es UTC.
    local = (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(LOCAL_TZ)
    return f"{local.day} {_MESES[local.month - 1]}"


def describir(conn: Any, user_id: int, origenes: Iterable[str]) -> dict[str, str]:
    """`asistente:<id>` → «Lo pediste al asistente el 14 oct: «…»» (para mostrar de dónde vino)."""
    ids = {
        int(o.split(":", 1)[1]) for o in origenes if o.startswith("asistente:") and o[10:].isdigit()
    }
    if not ids:
        return {}
    rows = conn.execute(
        text(
            "SELECT id, canal, texto, created_at FROM assistant_turns "
            "WHERE user_id = :u AND id = ANY(:ids)"
        ),
        {"u": user_id, "ids": list(ids)},
    ).all()
    out: dict[str, str] = {}
    for tid, canal, texto, at in rows:
        donde = "en la app" if canal == "app" else "por Telegram"
        pedido = " ".join(str(texto).split())
        pedido = pedido if len(pedido) <= 140 else pedido[:139] + "…"
        out[f"asistente:{tid}"] = f"Lo pediste al asistente {donde} el {_fecha(at)}: «{pedido}»"
    return out


def texto_origen(origen: str | None, at: datetime | None, descs: dict[str, str]) -> str:
    """Cómo llegó algo creado a mano: el turno del asistente, la app, o sin rastro (lo de antes)."""
    if origen and origen.startswith("asistente:"):
        return descs.get(origen) or "Lo pidió el asistente"
    if origen == "app":
        return f"Lo anotaste en la app el {_fecha(at)}" if at else "Lo anotaste en la app"
    return sin_rastro(at)


def sin_rastro(at: datetime | None) -> str:
    """Lo creado a mano antes de que existiera el registro de turnos."""
    return f"Agregado a mano el {_fecha(at)}, sin registro de quién lo pidió" if at else ""
