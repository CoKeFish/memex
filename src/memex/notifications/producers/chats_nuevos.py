"""Productor `chats_nuevos`: pregunta, con botones, si registrar un grupo nuevo de chat.

Cada `cada_minutos` mira los grupos de las cuentas de chat (`memex.chats_nuevos.descubrir`); por
cada grupo `pendiente` emite UN aviso (`chat_nuevo:<id>`) con tres botones: «Cercano» (íntimo: lo
lee todo), «Abierto» (anuncios: solo si le hablan o le piden algo) y «No». El botón lo atiende el
asistente de Telegram (`memex:chat:<id>:<decisión>`) y la app desde Avisos. Siempre plantilla.

Como `verificar_cuentas`, hace I/O de red (lista los diálogos de Telegram) y abre sus conexiones.
"""

from __future__ import annotations

from datetime import datetime

from memex.chats_nuevos import service
from memex.notifications.producers import Draft, ProducerContext, ProducerSpec

NAME = "chats_nuevos"
KIND = "chats.nuevo"
#: Prefijo del `callback_data` de los botones: `memex:chat:<id>:<decisión>`.
CALLBACK = "memex:chat"

_PLATAFORMA = {"telegram": "Telegram", "whatsapp": "WhatsApp"}
#: Última pasada por usuario (en el proceso del daemon): listar diálogos no es para cada tick.
_ultima: dict[int, datetime] = {}


def acciones(chat_row_id: int) -> list[list[str]]:
    return [
        ["Cercano", f"{CALLBACK}:{chat_row_id}:cercano"],
        ["Abierto", f"{CALLBACK}:{chat_row_id}:abierto"],
        ["No", f"{CALLBACK}:{chat_row_id}:no"],
    ]


async def produce(ctx: ProducerContext) -> list[Draft]:
    previa = _ultima.get(ctx.user_id)
    if previa is None or (ctx.now - previa).total_seconds() >= 60 * int(ctx.config["cada_minutos"]):
        _ultima[ctx.user_id] = ctx.now
        await service.descubrir(ctx.user_id)
    out: list[Draft] = []
    for p in service.pendientes(ctx.conn, ctx.user_id):
        donde = _PLATAFORMA.get(str(p["plataforma"]), str(p["plataforma"]))
        nombre = str(p["nombre"]) or "sin nombre"
        out.append(
            Draft(
                kind=KIND,
                severity="info",
                dedup_key=f"chat_nuevo:{p['id']}",
                title=f"Grupo nuevo en {donde}: «{nombre}»",
                body=(
                    "¿Lo registro en memex? Cercano: lo leo todo (amigos, trabajo). "
                    "Abierto: solo te aviso si te hablan o te piden algo."
                ),
                facts={
                    "chat_conocido_id": int(p["id"]),
                    "plataforma": str(p["plataforma"]),
                    "nombre": nombre,
                    "acciones": acciones(int(p["id"])),
                },
            )
        )
    return out


SPEC = ProducerSpec(
    name=NAME,
    audience="personal",
    description="Pregunta si registrar cada grupo nuevo de Telegram o WhatsApp (botones).",
    default_enabled=True,
    default_render="plantilla",
    default_config={"cada_minutos": 30},
    produce=produce,
    llm_allowed=False,
)
