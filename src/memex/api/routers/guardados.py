"""Guardados: enlaces y notas que la persona manda para revisar después.

- POST   /guardados             — guarda lo compartido (texto libre, con o sin enlace). Responde
                                  de inmediato; la página se abre después, en segundo plano.
- GET    /guardados             — la lista (`estado=por_revisar|visto|todos`, `q` busca)
- POST   /guardados/{id}/estado — «Visto» o volver a «por revisar»
- DELETE /guardados/{id}        — borrar
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from memex.api.auth import current_user_id
from memex.db import connection
from memex.guardados import pagina, store
from memex.logging import get_logger

router = APIRouter(prefix="/guardados", tags=["guardados"])

UserID = Annotated[int, Depends(current_user_id)]

_log = get_logger("memex.api.guardados")


class GuardadoRow(BaseModel):
    id: int
    url: str | None = None
    texto: str
    titulo: str
    sitio: str
    descripcion: str
    lectura: str
    estado: str
    origen: str
    created_at: datetime
    visto_at: datetime | None = None


class GuardadoList(BaseModel):
    items: list[GuardadoRow]
    por_revisar: int
    visto: int


class GuardadoNuevo(BaseModel):
    texto: str = Field(default="", max_length=20_000)
    titulo: str = Field(default="", max_length=500)
    origen: Literal["app", "compartir", "nota"] = "app"


class GuardadoCreado(GuardadoRow):
    nuevo: bool


class GuardadoEstado(BaseModel):
    estado: Literal["por_revisar", "visto"]


def _guardar(user_id: int, body: GuardadoNuevo) -> tuple[dict[str, Any], bool]:
    with connection() as conn:
        return store.guardar(conn, user_id, body.texto, titulo=body.titulo, origen=body.origen)


def leer_pagina(guardado_id: int, url: str) -> None:
    """Abre la página de un guardado y anota lo que declara. Nunca lanza: un enlace que no abre
    queda como `fallo` y el guardado sigue ahí con lo que se compartió."""
    try:
        leida = pagina.leer(url)
    except Exception as e:  # la lectura no puede tumbar el proceso de la API
        _log.warning("guardados.lectura.error", id=guardado_id, error=str(e)[:200])
        leida = None
    with connection() as conn:
        store.completar(conn, guardado_id, leida)
    _log.info("guardados.lectura", id=guardado_id, ok=leida is not None)


def _listar(user_id: int, estado: str | None, q: str | None, limit: int) -> dict[str, Any]:
    with connection() as conn:
        items = store.listar(conn, user_id, estado=estado, q=q, limit=limit)
        return {"items": items, **store.cuenta(conn, user_id)}


def _marcar(user_id: int, guardado_id: int, estado: str) -> bool:
    with connection() as conn:
        return store.marcar(conn, user_id, guardado_id, estado)


def _borrar(user_id: int, guardado_id: int) -> bool:
    with connection() as conn:
        return store.borrar(conn, user_id, guardado_id)


@router.post("", response_model=GuardadoCreado)
async def crear(body: GuardadoNuevo, tareas: BackgroundTasks, user_id: UserID) -> dict[str, Any]:
    try:
        row, nuevo = await asyncio.to_thread(_guardar, user_id, body)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if row["lectura"] == "pendiente" and row["url"]:
        tareas.add_task(leer_pagina, int(row["id"]), str(row["url"]))
    _log.info("guardados.creado", id=row["id"], nuevo=nuevo, origen=body.origen)
    return {**row, "nuevo": nuevo}


@router.get("", response_model=GuardadoList)
async def listar(
    user_id: UserID,
    estado: Literal["por_revisar", "visto", "todos"] = "por_revisar",
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, Any]:
    return await asyncio.to_thread(
        _listar, user_id, None if estado == "todos" else estado, q, limit
    )


@router.post("/{guardado_id}/estado")
async def set_estado(guardado_id: int, body: GuardadoEstado, user_id: UserID) -> dict[str, Any]:
    if not await asyncio.to_thread(_marcar, user_id, guardado_id, body.estado):
        raise HTTPException(status_code=404, detail="no existe")
    return {"id": guardado_id, "estado": body.estado}


@router.delete("/{guardado_id}")
async def eliminar(guardado_id: int, user_id: UserID) -> dict[str, Any]:
    if not await asyncio.to_thread(_borrar, user_id, guardado_id):
        raise HTTPException(status_code=404, detail="no existe")
    return {"id": guardado_id, "borrado": True}
