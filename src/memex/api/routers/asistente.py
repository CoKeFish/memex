"""El asistente dentro de la app: el MISMO gateway que el bot de Telegram (mismo cerebro, mismas
herramientas, mismas confirmaciones de escritura, misma transcripción de audio), servido por HTTP.

La conversación de la app es una sesión propia (no se mezcla con la de Telegram): el gateway
guarda el historial y las propuestas pendientes en memoria, por chat. Un turno espera la
respuesta completa (5 a 20 s con el cerebro por API; más con una foto); la app muestra «pensando…».

- `POST /asistente/mensaje`: texto y/o una nota de voz (multipart), y opcionalmente
  `contexto`: lo que el usuario tiene en pantalla (el micrófono flotante lo manda). Devuelve
  los mensajes que el asistente mandaría al chat, con sus botones (Confirmar / Cancelar una
  propuesta).
- `POST /asistente/voz`: la nota de voz en JSON (base64), para la app del celular.
- `POST /asistente/accion`: el botón apretado (el `accion` que vino en un mensaje).
- `POST /asistente/fotos`: una o varias fotos (base64) con un texto opcional; van juntas en un
  solo turno.
- `GET /asistente/conversaciones` y `GET /asistente/conversaciones/{id}`: las conversaciones
  guardadas del chat de la app y los mensajes de una, para pintarlos. Abrir una nueva, retomar,
  deshacer, repetir o detener se hace con los comandos del chat (`/nuevo`, `/retomar id:<n>`,
  `/deshacer`…) por `POST /asistente/escrito`.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from memex.api.auth import current_user_id
from memex.assistant import sesiones
from memex.assistant.config import AssistantSettings
from memex.assistant.gateway import Gateway, Incoming, Outgoing, lo_que_dijo
from memex.logging import get_logger

router = APIRouter(prefix="/asistente", tags=["asistente"])
UserID = Annotated[int, Depends(current_user_id)]
_log = get_logger("memex.api.asistente")

#: La sesión de la app no comparte id con ningún chat de Telegram (que son positivos).
_CHAT_BASE = -1_000_000
_MAX_AUDIO_BYTES = 20 * 1024 * 1024
#: Fotos por turno y peso de cada una ya decodificada (la app las achica antes de mandar).
_MAX_FOTOS = 10
_MAX_FOTO_BYTES = 12 * 1024 * 1024
_SUFIJO_FOTO = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
_SUFIJOS = {".ogg", ".oga", ".opus", ".webm", ".mp3", ".m4a", ".mp4", ".wav", ".aac", ".flac"}

_gateways: dict[int, Gateway] = {}
_lock = asyncio.Lock()


async def _gateway(user_id: int) -> Gateway:
    """Un gateway por usuario, armado una vez (el cerebro y el transcriptor se reusan)."""
    async with _lock:
        gw = _gateways.get(user_id)
        if gw is None:
            from memex.assistant.cli import _build_gateway

            gw = await asyncio.to_thread(
                _build_gateway, AssistantSettings(), allowed=frozenset({user_id})
            )
            _gateways[user_id] = gw
        return gw


class Boton(BaseModel):
    etiqueta: str
    accion: str


class MensajeAsistente(BaseModel):
    texto: str
    botones: list[Boton] = Field(default_factory=list)
    #: Lo que el asistente consultó, para dibujarlo como vista (`assistant/vistas.py`).
    vistas: list[dict[str, Any]] = Field(default_factory=list)


class RespuestaAsistente(BaseModel):
    mensajes: list[MensajeAsistente]


class AccionIn(BaseModel):
    accion: str = Field(min_length=1, max_length=200)


def _a_dto(outs: list[Outgoing]) -> dict[str, Any]:
    return {
        "mensajes": [
            {
                "texto": o.text,
                "botones": [{"etiqueta": e, "accion": a} for e, a in o.buttons],
                "vistas": o.views,
            }
            for o in outs
        ]
    }


async def _turno(user_id: int, inc: Incoming) -> dict[str, Any]:
    gw = await _gateway(user_id)
    outs: list[Outgoing] = []

    async def send(out: Outgoing) -> None:
        outs.append(out)

    try:
        await gw.handle(inc, send)
    except Exception as e:  # el usuario merece saber qué pasó; el detalle queda en el log
        _log.exception("asistente.turno_fallo", user_id=user_id, kind=inc.kind)
        raise HTTPException(
            status_code=502, detail=f"El asistente falló: {type(e).__name__}"
        ) from e
    return _a_dto(outs)


@router.post("/mensaje", response_model=RespuestaAsistente)
async def mensaje(
    user_id: UserID,
    texto: Annotated[str, Form(max_length=4000)] = "",
    audio: Annotated[UploadFile | None, File(description="Nota de voz (webm, ogg, m4a…)")] = None,
    contexto: Annotated[str, Form(max_length=8000)] = "",
) -> dict[str, Any]:
    chat = _CHAT_BASE - user_id
    if audio is None:
        if not texto.strip():
            raise HTTPException(status_code=422, detail="Falta el texto o el audio.")
        return await _turno(
            user_id,
            Incoming(
                chat, user_id, "text", text=texto, context=contexto, views=True, channel="app"
            ),
        )

    sufijo = Path(audio.filename or "").suffix.lower()
    if sufijo not in _SUFIJOS:
        sufijo = ".webm" if "webm" in (audio.content_type or "") else ".ogg"
    carpeta = AssistantSettings().media_path / f"app-{user_id}"
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{uuid.uuid4().hex}{sufijo}"
    escritos = 0
    with destino.open("wb") as f:
        while chunk := await audio.read(1024 * 256):
            escritos += len(chunk)
            if escritos > _MAX_AUDIO_BYTES:
                f.close()
                destino.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="El audio supera 20 MB.")
            f.write(chunk)
    try:
        return await _turno(
            user_id,
            Incoming(
                chat,
                user_id,
                "voice",
                text=texto,
                audio=destino,
                context=contexto,
                views=True,
                channel="app",
            ),
        )
    finally:
        destino.unlink(missing_ok=True)


class EscritoIn(BaseModel):
    """Un mensaje escrito en JSON (lo que usa la app)."""

    texto: str = Field(min_length=1, max_length=4000)
    contexto: str = Field(default="", max_length=8000)


@router.post("/escrito", response_model=RespuestaAsistente)
async def escrito(user_id: UserID, body: EscritoIn) -> dict[str, Any]:
    if not body.texto.strip():
        raise HTTPException(status_code=422, detail="Falta el texto.")
    chat = _CHAT_BASE - user_id
    return await _turno(
        user_id,
        Incoming(
            chat,
            user_id,
            "text",
            text=body.texto,
            context=body.contexto,
            views=True,
            channel="app",
        ),
    )


class VozIn(BaseModel):
    """Nota de voz en JSON (base64): lo que usa la app; el multipart sigue en `/mensaje`."""

    audio_b64: str = Field(min_length=1, max_length=28_000_000)
    tipo: str = Field(default="audio/webm", max_length=80)
    texto: str = Field(default="", max_length=4000)
    contexto: str = Field(default="", max_length=8000)


@router.post("/voz", response_model=RespuestaAsistente)
async def voz(user_id: UserID, body: VozIn) -> dict[str, Any]:
    try:
        data = base64.b64decode(body.audio_b64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(status_code=422, detail="El audio no es base64 válido.") from e
    if not data:
        raise HTTPException(status_code=422, detail="El audio está vacío.")
    if len(data) > _MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="El audio supera 20 MB.")
    return await _voz_turno(user_id, data, body.tipo, body.texto, body.contexto)


async def _voz_turno(
    user_id: int, data: bytes, tipo: str, texto: str, contexto: str
) -> dict[str, Any]:
    sufijo = ".ogg" if "ogg" in tipo else ".m4a" if "mp4" in tipo else ".webm"
    carpeta = AssistantSettings().media_path / f"app-{user_id}"
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{uuid.uuid4().hex}{sufijo}"
    destino.write_bytes(data)
    chat = _CHAT_BASE - user_id
    try:
        return await _turno(
            user_id,
            Incoming(
                chat,
                user_id,
                "voice",
                text=texto,
                audio=destino,
                context=contexto,
                views=True,
                channel="app",
            ),
        )
    finally:
        destino.unlink(missing_ok=True)


@router.post("/accion", response_model=RespuestaAsistente)
async def accion(user_id: UserID, body: AccionIn) -> dict[str, Any]:
    chat = _CHAT_BASE - user_id
    return await _turno(
        user_id, Incoming(chat, user_id, "callback", callback_data=body.accion, channel="app")
    )


class FotoIn(BaseModel):
    b64: str = Field(min_length=1, max_length=17_000_000)
    tipo: str = Field(default="image/jpeg", max_length=40)


class FotosIn(BaseModel):
    """Una o varias fotos con un texto opcional: un solo turno (el asistente las lee juntas)."""

    imagenes: list[FotoIn] = Field(min_length=1, max_length=_MAX_FOTOS)
    texto: str = Field(default="", max_length=4000)
    contexto: str = Field(default="", max_length=8000)


@router.post("/fotos", response_model=RespuestaAsistente)
async def fotos(user_id: UserID, body: FotosIn) -> dict[str, Any]:
    carpeta = AssistantSettings().media_path / f"app-{user_id}"
    carpeta.mkdir(parents=True, exist_ok=True)
    destinos: list[Path] = []
    try:
        for i, foto in enumerate(body.imagenes, start=1):
            sufijo = _SUFIJO_FOTO.get(foto.tipo.split(";")[0].strip().lower())
            if sufijo is None:
                raise HTTPException(
                    status_code=422, detail=f"La foto {i} no es una imagen que sepa leer."
                )
            try:
                data = base64.b64decode(foto.b64, validate=True)
            except (binascii.Error, ValueError) as e:
                raise HTTPException(
                    status_code=422, detail=f"La foto {i} no es base64 válido."
                ) from e
            if not data:
                raise HTTPException(status_code=422, detail=f"La foto {i} está vacía.")
            if len(data) > _MAX_FOTO_BYTES:
                raise HTTPException(status_code=413, detail=f"La foto {i} supera 12 MB.")
            destino = carpeta / f"{uuid.uuid4().hex}{sufijo}"
            destino.write_bytes(data)
            destinos.append(destino)
        chat = _CHAT_BASE - user_id
        return await _turno(
            user_id,
            Incoming(
                chat,
                user_id,
                "photo",
                text=body.texto,
                images=tuple(destinos),
                context=body.contexto,
                views=True,
                channel="app",
            ),
        )
    finally:
        for d in destinos:
            d.unlink(missing_ok=True)


class ConversacionOut(BaseModel):
    id: int
    titulo: str
    turnos: int
    ultima: str
    actual: bool


class ConversacionesOut(BaseModel):
    conversaciones: list[ConversacionOut]


@router.get("/conversaciones", response_model=ConversacionesOut)
async def conversaciones(user_id: UserID) -> dict[str, Any]:
    """Las conversaciones guardadas del chat de la app, la más reciente primero."""
    chat = _CHAT_BASE - user_id
    gw = await _gateway(user_id)
    actual = gw.conversacion_actual(chat, canal="app", user_id=user_id)
    lista = await asyncio.to_thread(sesiones.listar, "app", chat, limit=30)
    return {
        "conversaciones": [
            {
                "id": c.id,
                "titulo": c.title,
                "turnos": c.turnos,
                "ultima": c.last_active_at.isoformat(),
                "actual": c.id == actual,
            }
            for c in lista
        ]
    }


class MensajeGuardado(BaseModel):
    de: str
    texto: str
    cuando: str
    fotos: int = 0
    voz: bool = False


class ConversacionMensajes(BaseModel):
    id: int
    mensajes: list[MensajeGuardado]


@router.get("/conversaciones/{conv_id}", response_model=ConversacionMensajes)
async def conversacion(conv_id: int, user_id: UserID) -> dict[str, Any]:
    """Los mensajes de una conversación guardada, para pintarla al retomarla."""
    chat = _CHAT_BASE - user_id
    turnos = await asyncio.to_thread(sesiones.turnos_para_mostrar, conv_id, "app", chat)
    if turnos is None:
        raise HTTPException(status_code=404, detail="No encontré esa conversación.")
    mensajes: list[dict[str, Any]] = []
    for t in turnos:
        dicho, n_fotos = lo_que_dijo(t["texto"])
        cuando = t["cuando"].isoformat()
        mensajes.append(
            {
                "de": "yo",
                "texto": dicho,
                "cuando": cuando,
                "fotos": n_fotos,
                "voz": t["kind"] == "voice",
            }
        )
        if t["respuesta"]:
            mensajes.append({"de": "memex", "texto": t["respuesta"], "cuando": cuando})
    return {"id": conv_id, "mensajes": mensajes}
