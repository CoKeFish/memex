"""Respuestas sugeridas: los mensajes dirigidos a la persona que piden contestar, con borrador.

- GET  /respuestas             — las pendientes (qué piden, para cuándo, el borrador, dónde quedó)
- POST /respuestas/{id}/estado — «Ya respondí» (`respondida`), «No hace falta» (`descartada`) o
                                 reabrir (`pendiente`)
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from memex.api.auth import current_user_id
from memex.db import connection
from memex.respuestas.service import marcar, pendientes

router = APIRouter(prefix="/respuestas", tags=["respuestas"])

UserID = Annotated[int, Depends(current_user_id)]


class RespuestaRow(BaseModel):
    id: int
    inbox_id: int
    canal: str
    via: str
    de: str
    correo: str | None = None
    donde: str
    fuente: str
    recibido: datetime
    pide: str
    plazo: date | None = None
    urgencia: str
    asunto: str
    borrador: str
    faltan: list[str]
    borrador_en: dict[str, Any]


class RespuestaList(BaseModel):
    items: list[RespuestaRow]


class RespuestaEstado(BaseModel):
    status: Literal["respondida", "descartada", "pendiente"]


def _list(user_id: int) -> list[dict[str, Any]]:
    with connection() as conn:
        return pendientes(conn, user_id)


def _marcar(user_id: int, rid: int, status: str) -> bool:
    with connection() as conn:
        return marcar(conn, user_id, rid, status)


@router.get("", response_model=RespuestaList)
async def list_respuestas(user_id: UserID) -> dict[str, Any]:
    return {"items": await asyncio.to_thread(_list, user_id)}


@router.post("/{respuesta_id}/estado")
async def set_estado(respuesta_id: int, body: RespuestaEstado, user_id: UserID) -> dict[str, Any]:
    if not await asyncio.to_thread(_marcar, user_id, respuesta_id, body.status):
        raise HTTPException(status_code=404, detail="no existe")
    return {"id": respuesta_id, "status": body.status}
