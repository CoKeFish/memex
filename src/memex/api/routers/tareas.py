"""API del módulo tareas: lectura con los mismos filtros del CLI (estado —pendiente por default—,
vencidas, fecha límite, asunto, texto) y el cambio de estado desde el dashboard (completar, reabrir,
cancelar) y el alta rápida (`POST /tareas`, el «Anotar» de la app; pasa por el mismo dedup que la
CLI). La edición sigue por la CLI / el agente."""

from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from memex.api.auth import current_user_id
from memex.api.schemas import (
    RecordatorioPolitica,
    RecordatorioSet,
    TareaCreate,
    TareaCreated,
    TareaDiscard,
    TareaList,
    TareaMerge,
    TareaParentSet,
    TareaPatch,
    TareaRow,
    TareaStatusSet,
)
from memex.assistant import turnos
from memex.core.localtime import LOCAL_TZ
from memex.core.origen import origen_de
from memex.db import connection
from memex.modules.tareas.module import (
    TareaNotFoundError,
    add,
    discard,
    get,
    list_tareas,
    set_status,
    update,
)
from memex.notifications import recordatorios as rec

router = APIRouter(prefix="/tareas", tags=["tareas"])

UserID = Annotated[int, Depends(current_user_id)]


@router.get("", response_model=TareaList)
async def list_tareas_endpoint(
    user_id: UserID,
    status: str = "pendiente",
    overdue: bool = False,
    due_before: date | None = None,
    asunto_id: int | None = None,
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    category: str | None = None,
    para_evento: bool | None = None,
    due_after: date | None = None,
) -> dict[str, Any]:
    """Tareas del user: seguridad primero, luego vencidas, fecha límite, las sin fecha al final.
    `category` filtra (seguridad | entrega | tramite | pago | inscripcion | dinamica | otro).
    `para_evento=true` = solo los preparativos (tareas PARA un evento vivo); `due_after` = con
    fecha desde ese día (la app pide `status=all&para_evento=true&due_after=hoy`)."""
    try:
        with connection() as conn:
            rows = list_tareas(
                conn,
                user_id,
                status=status,
                overdue_only=overdue,
                due_before=due_before,
                asunto_id=asunto_id,
                q=q,
                limit=limit,
                category=category,
                para_evento=para_evento,
                due_after=due_after,
            )
            _con_origen(conn, user_id, rows)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {"count": len(rows), "items": rows}


def _con_origen(conn: Any, user_id: int, rows: list[dict[str, Any]]) -> None:
    """`origen_texto` para lo creado a mano sin mensaje de origen: quién la pidió (el asistente,
    la app) o que no hay rastro. Con mensaje, «Ver mensaje» ya lo dice."""
    origenes = {str((r.get("metadata") or {}).get("origen")) for r in rows} - {"None"}
    descs = turnos.describir(conn, user_id, origenes)
    for r in rows:
        if r.get("source_inbox_ids") or r.get("origin") not in ("manual", "agent"):
            r["origen_texto"] = ""
            continue
        r["origen_texto"] = turnos.texto_origen(
            (r.get("metadata") or {}).get("origen"), r.get("created_at"), descs
        )


@router.post("", response_model=TareaCreated, status_code=201)
async def create_tarea_endpoint(user_id: UserID, body: TareaCreate) -> dict[str, Any]:
    """Alta rápida. Si ya hay una pendiente igual (mismo dedup que la CLI), devuelve esa con
    `deduped=True` en vez de duplicarla."""
    try:
        with connection() as conn, origen_de("app"):
            row = add(
                conn,
                user_id,
                title=body.title,
                description=body.description,
                due_on=body.due_on,
                priority=body.priority,
                origin="manual",
                evento_id=body.evento_id,
                momento=body.momento,
            )
            tarea = get(conn, user_id, int(row["id"]))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {"tarea": tarea, "deduped": bool(row.get("deduped"))}


@router.get("/{tarea_id}", response_model=TareaRow)
async def get_tarea_endpoint(user_id: UserID, tarea_id: int) -> dict[str, Any]:
    try:
        with connection() as conn:
            return get(conn, user_id, tarea_id)
    except TareaNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.patch("/{tarea_id}", response_model=TareaRow)
async def patch_endpoint(user_id: UserID, tarea_id: int, body: TareaPatch) -> dict[str, Any]:
    """Corrige título, fecha, prioridad, asunto, o para qué evento es (el menú de la tarea en la
    app)."""
    sent = body.model_fields_set
    kwargs: dict[str, Any] = {}
    if "title" in sent and body.title is not None:
        kwargs["title"] = body.title
    if "due_on" in sent:
        kwargs["due_on"] = body.due_on
    if "priority" in sent and body.priority is not None:
        kwargs["priority"] = body.priority
    if "asunto_id" in sent:
        kwargs["asunto"] = body.asunto_id
    if "evento_id" in sent:
        kwargs["evento"] = body.evento_id
    if "momento" in sent:
        kwargs["momento"] = body.momento
    if not kwargs:
        raise HTTPException(status_code=422, detail="nada que corregir")
    try:
        with connection() as conn:
            return update(conn, user_id, tarea_id, **kwargs)
    except TareaNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/{tarea_id}/discard", response_model=TareaRow)
async def discard_endpoint(user_id: UserID, tarea_id: int, body: TareaDiscard) -> dict[str, Any]:
    """«No es una tarea»: la cancela, bloquea que la extracción la vuelva a crear y deja feedback
    sobre el mensaje de origen."""
    try:
        with connection() as conn:
            return discard(conn, user_id, tarea_id, reason=body.reason, note=body.note)
    except TareaNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/{tarea_id}/parent", response_model=TareaRow)
async def set_parent_endpoint(
    user_id: UserID, tarea_id: int, body: TareaParentSet
) -> dict[str, Any]:
    """Cuelga la tarea como paso de un proyecto (otra tarea del mismo asunto) o la descuelga."""
    try:
        with connection() as conn:
            return update(conn, user_id, tarea_id, parent=body.parent_id)
    except TareaNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/{tarea_id}/merge", response_model=TareaRow)
async def merge_endpoint(user_id: UserID, tarea_id: int, body: TareaMerge) -> dict[str, Any]:
    """«Estas dos son la misma»: la tarea `absorb_id` se funde en `tarea_id` (que es la que
    queda) y queda cancelada. Devuelve la que queda, ya enriquecida."""
    from memex.modules.tareas.module import get, merge_tareas

    try:
        with connection() as conn:
            merge_tareas(conn, user_id, into=tarea_id, absorb=body.absorb_id)
            return get(conn, user_id, tarea_id)
    except TareaNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/{tarea_id}/status", response_model=TareaRow)
async def set_status_endpoint(
    user_id: UserID, tarea_id: int, body: TareaStatusSet
) -> dict[str, Any]:
    """Completar (`completada`), reabrir (`pendiente`) o cancelar una tarea desde el dashboard."""
    try:
        with connection() as conn:
            return set_status(conn, user_id, tarea_id, body.status)
    except TareaNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.put("/{tarea_id}/recordatorio", response_model=RecordatorioPolitica)
async def set_recordatorio_endpoint(
    user_id: UserID, tarea_id: int, body: RecordatorioSet
) -> dict[str, Any]:
    """Cuándo recordar esta tarea en el resumen (vencida): `cada_dias` y/o `desde`. Sin política
    propia, la tarea hereda la de su asunto. Que venza hoy o en los próximos días se avisa igual."""
    try:
        with connection() as conn:
            get(conn, user_id, tarea_id)
            pol = rec.set_policy(
                conn,
                user_id,
                "tarea",
                tarea_id,
                cada_dias=body.cada_dias,
                desde=body.desde,
                nota=body.nota,
                today=datetime.now(LOCAL_TZ).date(),
            )
    except TareaNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    out = rec.as_dict(pol)
    assert out is not None
    return out


@router.delete("/{tarea_id}/recordatorio", status_code=204)
async def clear_recordatorio_endpoint(user_id: UserID, tarea_id: int) -> None:
    """Vuelve a la cadencia general (o a la política del asunto)."""
    try:
        with connection() as conn:
            get(conn, user_id, tarea_id)
            rec.clear_policy(conn, user_id, "tarea", tarea_id)
    except TareaNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
