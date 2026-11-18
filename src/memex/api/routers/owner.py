"""API del perfil del dueño: cómo se llama la persona que lee (ver `memex.core.owner`).

Los modelos lo reciben en cada llamada para saber cuál de los nombres de un texto es ella. Sin
perfil nada cambia; con perfil, lo que un mensaje le asigna con su nombre es suyo y lo que le
asigna a otro nombre no lo es."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException

from memex.api.auth import current_user_id
from memex.api.schemas import OwnerProfileOut, OwnerProfileSet
from memex.core.owner import get_profile, set_profile
from memex.db import connection
from memex.logging import get_logger
from memex.modules.identidades.yo import ficha_del_dueno

router = APIRouter(prefix="/owner-profile", tags=["owner"])
UserID = Annotated[int, Depends(current_user_id)]
_log = get_logger("memex.api.owner")


@router.get("", response_model=OwnerProfileOut)
async def get_owner_profile(user_id: UserID) -> dict[str, Any]:
    with connection() as conn:
        profile = get_profile(conn, user_id)
        ficha = ficha_del_dueno(conn, user_id)
    return {"names": list(profile.names), "about": profile.about, "ficha": ficha}


@router.put("", response_model=OwnerProfileOut)
async def put_owner_profile(user_id: UserID, body: OwnerProfileSet) -> dict[str, Any]:
    """Reemplaza lo que venga (`names` y/o `about`); lo que no viene queda como estaba. 422 si se
    pasa de los topes."""
    fields = body.model_dump(exclude_unset=True)
    with connection() as conn:
        try:
            profile = set_profile(conn, user_id, **fields)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        ficha = ficha_del_dueno(conn, user_id)
    # Sin los nombres en el log: son datos personales.
    _log.info("owner.profile.set", user_id=user_id, names=len(profile.names))
    return {"names": list(profile.names), "about": profile.about, "ficha": ficha}
