"""Grupos nuevos de Telegram/WhatsApp que memex todavía no lee, y la decisión del dueño.

- GET  /chats-nuevos               — los grupos por decidir
- POST /chats-nuevos/{id}/decision — `cercano` (modo íntimo), `abierto` (anuncios) o `no`. Al
                                     registrar, trae ya los mensajes del grupo (Telegram por la
                                     traída de la fuente; WhatsApp vuelca su bandeja) y descarta
                                     el aviso. Lo llaman el botón del bot y Avisos de la app.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from memex.api.auth import current_user_id
from memex.chats_nuevos import service
from memex.chats_nuevos.service import Registrado
from memex.db import connection
from memex.logging import get_logger

router = APIRouter(prefix="/chats-nuevos", tags=["chats-nuevos"])

UserID = Annotated[int, Depends(current_user_id)]

_log = get_logger("memex.api.chats_nuevos")

_PLATAFORMA = {"telegram": "Telegram", "whatsapp": "WhatsApp"}


class ChatNuevo(BaseModel):
    id: int
    plataforma: str
    chat_id: str
    nombre: str
    visto_at: datetime


class Decision(BaseModel):
    decision: Literal["cercano", "abierto", "no"]


@router.get("")
async def list_chats_nuevos(user_id: UserID) -> dict[str, Any]:
    with connection() as conn:
        rows = service.pendientes(conn, user_id)
    return {"chats": [ChatNuevo.model_validate(r).model_dump() for r in rows]}


def _mensaje(r: Registrado) -> str:
    nombre = f"«{r.nombre}»" if r.nombre else "el grupo"
    if r.decision == "no":
        return f"Listo: no registro {nombre}."
    como = "como cercano (lo leo todo)" if r.decision == "cercano" else "como abierto"
    return f"Listo: registré {nombre} de {_PLATAFORMA.get(r.plataforma, r.plataforma)} {como}."


async def _traer(user_id: int, r: Registrado) -> None:
    """Trae ya los mensajes del grupo recién registrado (best-effort: si falla, la traída
    agendada lo levanta después)."""
    try:
        if r.plataforma == "telegram" and r.source_id is not None:
            from memex.api.routers.sources import fetch_source

            await fetch_source(
                r.source_id,
                user_id,
                dry_run=False,
                mode="incremental",
                since=None,
                until=None,
                limit=None,
                accounts=None,
            )
        elif r.plataforma == "whatsapp":
            from memex.whatsapp.runtime import runtime

            await runtime.reload_allowed(r.account_id)
            await runtime.drain(user_id, r.account_id, [r.chat_id])
    except Exception as e:
        _log.warning(
            "chats_nuevos.traer_fallo", plataforma=r.plataforma, error=f"{type(e).__name__}: {e}"
        )


@router.post("/{chat_row_id}/decision")
async def decidir(
    chat_row_id: int, body: Decision, user_id: UserID, tasks: BackgroundTasks
) -> dict[str, Any]:
    try:
        with connection() as conn:
            r = service.decidir(conn, user_id, chat_row_id, body.decision)
            conn.execute(
                text(
                    "UPDATE notifications SET dismissed_at = COALESCE(dismissed_at, NOW()), "
                    "updated_at = NOW() WHERE user_id = :uid AND dedup_key = :key"
                ),
                {"uid": user_id, "key": f"chat_nuevo:{chat_row_id}"},
            )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    if r.source_id is not None:
        tasks.add_task(_traer, user_id, r)
    return {"decision": r.decision, "mensaje": _mensaje(r)}
