"""Inventario: colecciones de cosas, para lo que se quiera llevar (cocina, armario, libros).

Una colección nace en blanco y define sus estados (opcionales) y sus campos. Si alguno de sus
estados manda a la lista de compras, la colección lleva compras; si no, es solo un registro.

- GET    /inventario                    — las colecciones y todas las cosas (con por qué comprar)
- POST   /inventario/colecciones        — crea una colección
- PATCH  /inventario/colecciones/{id}   — cambia su nombre, sus estados o sus campos
- DELETE /inventario/colecciones/{id}   — la borra con todas sus cosas
- POST   /inventario                    — anota una o varias cosas en una colección
- PATCH  /inventario/{id}               — cambia una cosa (estado, cantidad, colección, detalle…)
- POST   /inventario/{id}/comprado      — «lo compré»: vuelve al estado de partida
- POST   /inventario/{id}/posponer      — «todavía hay»: deja de sugerirla por unos días
- DELETE /inventario/{id}               — borrar
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from memex.api.auth import current_user_id
from memex.db import connection
from memex.inventario import store
from memex.logging import get_logger

router = APIRouter(prefix="/inventario", tags=["inventario"])

UserID = Annotated[int, Depends(current_user_id)]

_log = get_logger("memex.api.inventario")


class Estado(BaseModel):
    id: int
    nombre: str
    #: Una cosa en este estado va a la lista de compras.
    comprar: bool


class Campo(BaseModel):
    nombre: str = Field(min_length=1, max_length=40)
    #: Un campo de fecha guarda su valor como AAAA-MM-DD.
    tipo: Literal["texto", "fecha"] = "texto"


class Coleccion(BaseModel):
    id: int
    nombre: str
    #: En orden; el primero es el de partida (cosa recién anotada o recién comprada). Puede
    #: no tener ninguno: entonces sus cosas no tienen estado.
    estados: list[Estado]
    #: Los datos propios de las cosas de esta colección (talla, autor, cuándo se leyó).
    campos: list[Campo]
    #: Lleva compras: alguno de sus estados manda a la lista de compras.
    compras: bool


class EstadoDado(BaseModel):
    #: El número de un estado que ya existe; sin número, es uno nuevo (o el que se llame igual).
    id: int | None = None
    nombre: str = Field(min_length=1, max_length=60)
    comprar: bool = False


class ColeccionNueva(BaseModel):
    nombre: str = Field(min_length=1, max_length=80)
    #: Sin estados ni campos nace en blanco.
    estados: list[EstadoDado] | None = Field(default=None, max_length=20)
    campos: list[Campo] | None = Field(default=None, max_length=30)


class ColeccionCambio(BaseModel):
    """Solo lo que venga se cambia. `estados` es la lista completa, en orden (vacía = la
    colección queda sin estados)."""

    nombre: str | None = Field(default=None, min_length=1, max_length=80)
    estados: list[EstadoDado] | None = Field(default=None, max_length=20)
    #: La lista completa. El tipo de un campo que ya existe no se cambia.
    campos: list[Campo] | None = Field(default=None, max_length=30)


class Cosa(BaseModel):
    id: int
    nombre: str
    coleccion_id: int
    coleccion: str
    #: Sin estado si su colección no tiene estados (o se quitó el que tenía).
    estado_id: int | None = None
    estado: str | None = None
    #: El estado en que está pide comprar.
    comprar: bool
    cantidad: float | None = None
    unidad: str
    minimo: float | None = None
    dura_dias: int | None = None
    repuesto_at: datetime | None = None
    detalle: dict[str, str]
    nota: str
    created_at: datetime
    updated_at: datetime
    #: Lo que se deduce: cuánto dura (declarado o estimado de las compras), cuándo se acabaría y
    #: por qué toca comprarla (None si no toca).
    dura: int | None = None
    dura_origen: Literal["declarada", "estimada"] | None = None
    se_acaba: date | None = None
    motivo: Literal["estado", "cantidad", "por_acabarse"] | None = None


class Inventario(BaseModel):
    colecciones: list[Coleccion]
    #: Por colección y nombre. La lista de compras son las que traen `motivo`.
    cosas: list[Cosa]


class CosaNueva(BaseModel):
    #: Una o varias cosas con los mismos datos (cargar la cocina de una vez).
    nombres: list[str] = Field(min_length=1, max_length=100)
    coleccion_id: int
    #: Sin estado, el de partida de la colección.
    estado_id: int | None = None
    cantidad: float | None = Field(default=None, ge=0)
    unidad: str | None = Field(default=None, max_length=40)
    minimo: float | None = Field(default=None, ge=0)
    dura_dias: int | None = Field(default=None, gt=0)
    detalle: dict[str, str] | None = None
    nota: str | None = Field(default=None, max_length=2000)


class CosaAnotada(Cosa):
    nueva: bool


class CosaCambio(BaseModel):
    """Solo lo que venga se cambia. `cantidad`, `minimo` y `dura_dias` en `null` dejan de
    llevarse; en `detalle`, un valor vacío quita ese dato."""

    nombre: str | None = Field(default=None, min_length=1, max_length=200)
    coleccion_id: int | None = None
    estado_id: int | None = None
    cantidad: float | None = Field(default=None, ge=0)
    unidad: str | None = Field(default=None, max_length=40)
    minimo: float | None = Field(default=None, ge=0)
    dura_dias: int | None = Field(default=None, gt=0)
    detalle: dict[str, str] | None = None
    nota: str | None = Field(default=None, max_length=2000)


class Compra(BaseModel):
    cantidad: float | None = Field(default=None, gt=0)


#: Campos donde `null` es un valor (dejar de llevar ese dato), no «sin cambio».
_ANULABLES = frozenset({"cantidad", "minimo", "dura_dias"})
#: Cómo se llama en el módulo lo que la API recibe por número.
_POR_NUMERO = {"coleccion_id": "coleccion", "estado_id": "estado"}


def _todo(user_id: int) -> dict[str, Any]:
    with connection() as conn:
        return {
            "colecciones": store.colecciones(conn, user_id),
            "cosas": store.listar(conn, user_id),
        }


def _crear_coleccion(user_id: int, body: ColeccionNueva) -> dict[str, Any]:
    with connection() as conn:
        return store.crear_coleccion(
            conn,
            user_id,
            body.nombre,
            estados=[e.model_dump() for e in body.estados] if body.estados is not None else None,
            campos=[c.model_dump() for c in body.campos] if body.campos is not None else None,
        )


def _cambiar_coleccion(user_id: int, coleccion_id: int, body: ColeccionCambio) -> dict[str, Any]:
    with connection() as conn:
        return store.cambiar_coleccion(
            conn,
            user_id,
            coleccion_id,
            nombre=body.nombre,
            estados=[e.model_dump() for e in body.estados] if body.estados is not None else None,
            campos=[c.model_dump() for c in body.campos] if body.campos is not None else None,
        )


def _borrar_coleccion(user_id: int, coleccion_id: int) -> bool:
    with connection() as conn:
        return store.borrar_coleccion(conn, user_id, coleccion_id)


def _anotar(user_id: int, body: CosaNueva) -> list[dict[str, Any]]:
    nombres = [n for n in body.nombres if n.strip()]
    if not nombres:
        raise ValueError("falta el nombre de la cosa")
    out: list[dict[str, Any]] = []
    with connection() as conn:  # una transacción: o entran todas o ninguna
        for nombre in nombres:
            cosa, nueva = store.agregar(
                conn,
                user_id,
                nombre,
                coleccion=body.coleccion_id,
                estado=body.estado_id,
                cantidad=body.cantidad,
                unidad=body.unidad,
                minimo=body.minimo,
                dura_dias=body.dura_dias,
                detalle=body.detalle,
                nota=body.nota,
                origen="app",
            )
            out.append({**cosa, "nueva": nueva})
    return out


def _cambiar(user_id: int, cosa_id: int, cambios: dict[str, Any]) -> dict[str, Any]:
    with connection() as conn:
        return store.cambiar(conn, user_id, cosa_id, cambios, origen="app")


def _comprado(user_id: int, cosa_id: int, cantidad: float | None) -> dict[str, Any]:
    with connection() as conn:
        return store.comprado(conn, user_id, cosa_id, cantidad=cantidad, origen="app")


def _posponer(user_id: int, cosa_id: int) -> dict[str, Any]:
    with connection() as conn:
        return store.posponer(conn, user_id, cosa_id)


def _borrar(user_id: int, cosa_id: int) -> bool:
    with connection() as conn:
        return store.borrar(conn, user_id, cosa_id)


async def _hacer(fn: Any, *args: Any) -> Any:
    """Corre una escritura y traduce sus errores: no existe → 404; dato inválido o nombre en
    varias colecciones → 422 con el motivo."""
    try:
        return await asyncio.to_thread(fn, *args)
    except store.NoExiste as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (store.Ambigua, ValueError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("", response_model=Inventario)
async def ver(user_id: UserID) -> dict[str, Any]:
    return await asyncio.to_thread(_todo, user_id)


@router.post("/colecciones", response_model=Coleccion)
async def crear_coleccion(body: ColeccionNueva, user_id: UserID) -> dict[str, Any]:
    col: dict[str, Any] = await _hacer(_crear_coleccion, user_id, body)
    _log.info("inventario.coleccion.creada", id=col["id"], estados=len(col["estados"]))
    return col


@router.patch("/colecciones/{coleccion_id}", response_model=Coleccion)
async def cambiar_coleccion(
    coleccion_id: int, body: ColeccionCambio, user_id: UserID
) -> dict[str, Any]:
    if body.nombre is None and body.estados is None and body.campos is None:
        raise HTTPException(status_code=422, detail="no hay nada que cambiar")
    col: dict[str, Any] = await _hacer(_cambiar_coleccion, user_id, coleccion_id, body)
    _log.info(
        "inventario.coleccion.cambiada",
        id=coleccion_id,
        estados=len(col["estados"]),
        campos=len(col["campos"]),
    )
    return col


@router.delete("/colecciones/{coleccion_id}")
async def eliminar_coleccion(coleccion_id: int, user_id: UserID) -> dict[str, Any]:
    if not await asyncio.to_thread(_borrar_coleccion, user_id, coleccion_id):
        raise HTTPException(status_code=404, detail="no existe")
    _log.info("inventario.coleccion.borrada", id=coleccion_id)
    return {"id": coleccion_id, "borrada": True}


@router.post("", response_model=list[CosaAnotada])
async def anotar(body: CosaNueva, user_id: UserID) -> list[dict[str, Any]]:
    hechas: list[dict[str, Any]] = await _hacer(_anotar, user_id, body)
    _log.info(
        "inventario.anotado",
        cosas=len(hechas),
        nuevas=sum(1 for c in hechas if c["nueva"]),
        coleccion=body.coleccion_id,
    )
    return hechas


@router.patch("/{cosa_id}", response_model=Cosa)
async def cambiar(cosa_id: int, body: CosaCambio, user_id: UserID) -> dict[str, Any]:
    enviados = body.model_dump(exclude_unset=True)
    cambios = {
        _POR_NUMERO.get(k, k): v for k, v in enviados.items() if v is not None or k in _ANULABLES
    }
    if not cambios:
        raise HTTPException(status_code=422, detail="no hay nada que cambiar")
    cosa: dict[str, Any] = await _hacer(_cambiar, user_id, cosa_id, cambios)
    _log.info("inventario.cambiado", id=cosa_id, campos=sorted(cambios), estado=cosa["estado"])
    return cosa


@router.post("/{cosa_id}/comprado", response_model=Cosa)
async def comprado(cosa_id: int, user_id: UserID, body: Compra | None = None) -> dict[str, Any]:
    cosa: dict[str, Any] = await _hacer(
        _comprado, user_id, cosa_id, body.cantidad if body else None
    )
    _log.info("inventario.comprado", id=cosa_id)
    return cosa


@router.post("/{cosa_id}/posponer", response_model=Cosa)
async def posponer(cosa_id: int, user_id: UserID) -> dict[str, Any]:
    cosa: dict[str, Any] = await _hacer(_posponer, user_id, cosa_id)
    _log.info("inventario.pospuesto", id=cosa_id)
    return cosa


@router.delete("/{cosa_id}")
async def eliminar(cosa_id: int, user_id: UserID) -> dict[str, Any]:
    if not await asyncio.to_thread(_borrar, user_id, cosa_id):
        raise HTTPException(status_code=404, detail="no existe")
    _log.info("inventario.borrado", id=cosa_id)
    return {"id": cosa_id, "borrado": True}
