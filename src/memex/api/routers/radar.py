"""API del radar: anuncios próximos + ofertas de quien ya tratas, y las dos acciones del dueño
(«me interesa» → el anuncio pasa a provisional; «descartar» → sale del radar sin borrar nada).
Ver `memex.radar`."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from memex import radar
from memex.api.auth import current_user_id
from memex.api.schemas import RadarInteresaOut, RadarOut
from memex.core.localtime import LOCAL_TZ
from memex.db import connection
from memex.logging import get_logger
from memex.modules.calendar.manual import ManualEventError, set_commitment_level

router = APIRouter(prefix="/radar", tags=["radar"])
UserID = Annotated[int, Depends(current_user_id)]
_log = get_logger("memex.api.radar")


@router.get("", response_model=RadarOut)
async def get_radar(
    user_id: UserID,
    dias: Annotated[int, Query(ge=1, le=365)] = radar.DIAS_ANUNCIOS,
    dias_ofertas: Annotated[int, Query(ge=1, le=365)] = radar.DIAS_OFERTAS,
) -> dict[str, Any]:
    now = datetime.now(LOCAL_TZ)
    with connection() as conn:
        anuncios = radar.list_anuncios(conn, user_id, today=now.date(), dias=dias)
        ofertas = radar.list_ofertas(conn, user_id, now=now, dias=dias_ofertas)
    return {"anuncios": anuncios, "ofertas": ofertas, "dias": dias, "dias_ofertas": dias_ofertas}


@router.post("/anuncios/{consolidated_id}/interesa", response_model=RadarInteresaOut)
async def interesa(consolidated_id: int, user_id: UserID) -> dict[str, Any]:
    """«Me interesa»: el anuncio pasa a `provisional` (tu palabra manda: ninguna regla lo vuelve
    a tocar) y aparece en «Mis eventos» y en el resumen. Sale del radar por sí solo."""
    try:
        out = set_commitment_level(user_id, consolidated_id, "provisional")
    except ManualEventError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    _log.info("radar.interesa", consolidated_id=consolidated_id)
    return out


@router.post("/{kind}/{item_id}/descartar", status_code=204)
async def descartar(kind: str, item_id: int, user_id: UserID) -> None:
    """Esconde el elemento del radar. No borra: el evento sigue en el calendario como anuncio y el
    correo en el inbox."""
    if kind not in radar.KINDS:
        raise HTTPException(status_code=422, detail=f"kind inválido: {kind}")
    with connection() as conn:
        radar.dismiss(conn, user_id, kind, item_id)


@router.delete("/{kind}/{item_id}/descartar", status_code=204)
async def restaurar(kind: str, item_id: int, user_id: UserID) -> None:
    """Deshace un descarte."""
    if kind not in radar.KINDS:
        raise HTTPException(status_code=422, detail=f"kind inválido: {kind}")
    with connection() as conn:
        radar.undismiss(conn, user_id, kind, item_id)
