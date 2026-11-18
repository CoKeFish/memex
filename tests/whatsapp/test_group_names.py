"""El nombre de un grupo de WhatsApp: los mensajes en vivo no lo traen, así que se le pregunta a
WhatsApp al primer mensaje de un grupo desconocido y se repasan todos al conectar."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from neonize.proto.waE2E.WAWebProtobufsE2E_pb2 import Message
from sqlalchemy import text

from memex.db import connection
from memex.ingestors.whatsapp.parser import WaMessage
from memex.whatsapp import runtime as rt
from memex.whatsapp import store

GROUP = "120363000000000311@g.us"
OTHER = "120363000000000312@g.us"


def _info(jid: str, name: str) -> Any:
    user, server = jid.split("@", 1)
    return SimpleNamespace(
        JID=SimpleNamespace(User=user, Server=server), GroupName=SimpleNamespace(Name=name)
    )


class _Client:
    def __init__(self, names: dict[str, str], *, broken: bool = False) -> None:
        self.names = names
        self.broken = broken
        self.asked: list[str] = []
        self.listed = 0

    async def get_group_info(self, jid: Any) -> Any:
        full = f"{jid.User}@{jid.Server}"
        self.asked.append(full)
        if self.broken:
            raise RuntimeError("timeout")
        return _info(full, self.names.get(full, ""))

    async def get_joined_groups(self) -> list[Any]:
        self.listed += 1
        if self.broken:
            raise RuntimeError("timeout")
        return [_info(j, n) for j, n in self.names.items()]


def _account() -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO accounts (user_id, alias, provider, kind) "
                    "VALUES (1, :a, 'whatsapp', 'chat') RETURNING id"
                ),
                {"a": f"wa-{uuid4().hex[:8]}"},
            ).scalar_one()
        )


def _wm(jid: str) -> WaMessage:
    return WaMessage(
        chat_jid=jid,
        message_id=uuid4().hex,
        from_me=False,
        sender="57300",
        push_name="Ana",
        occurred_at=datetime(2026, 11, 10, 9, 0, tzinfo=UTC),
        message=Message(conversation="hola"),
    )


def _names(aid: int) -> dict[str, str]:
    with connection() as c:
        rows = c.execute(
            text("SELECT jid, name FROM whatsapp_chats WHERE account_id = :a"), {"a": aid}
        ).all()
    return {str(j): str(n) for j, n in rows}


@pytest.mark.asyncio
async def test_el_primer_mensaje_de_un_grupo_desconocido_lo_anota_con_su_nombre() -> None:
    aid = _account()
    client = _Client({GROUP: "Curso de pagos"})
    linked = rt._Linked(account_id=aid, user_id=1, client=client, connected=True)
    runtime = rt.WhatsAppRuntime()

    assert await runtime._ensure_group_name(linked, GROUP) == "Curso de pagos"
    runtime._ingest_one(linked, _wm(GROUP), [])
    assert _names(aid) == {GROUP: "Curso de pagos"}

    await runtime._ensure_group_name(linked, GROUP)  # ya se sabe: no vuelve a preguntar
    await runtime._ensure_group_name(linked, "573001112233@s.whatsapp.net")  # no es un grupo
    assert client.asked == [GROUP]


@pytest.mark.asyncio
async def test_si_whatsapp_no_responde_se_reintenta_mas_tarde(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client({GROUP: "Curso de pagos"}, broken=True)
    linked = rt._Linked(account_id=1, user_id=1, client=client, connected=True)
    runtime = rt.WhatsAppRuntime()

    assert await runtime._ensure_group_name(linked, GROUP) == ""
    assert await runtime._ensure_group_name(linked, GROUP) == ""  # no insiste con cada mensaje
    assert client.asked == [GROUP]

    client.broken = False
    monkeypatch.setattr(rt, "GROUP_NAME_RETRY_S", 0.0)
    assert await runtime._ensure_group_name(linked, GROUP) == "Curso de pagos"
    assert linked.names[GROUP] == "Curso de pagos"


@pytest.mark.asyncio
async def test_al_conectar_rellena_y_actualiza_los_nombres_sin_crear_chats() -> None:
    aid = _account()
    with connection() as c:
        for jid, name in ((GROUP, ""), (OTHER, "Nombre viejo")):
            store.upsert_chat(
                c, 1, aid, jid, name=name, kind="group", new_messages=1, first_at=None, last_at=None
            )
    silencioso = "120363000000000399@g.us"  # la cuenta está, pero nunca llegó un mensaje
    client = _Client({GROUP: "Curso de pagos", OTHER: "Nombre nuevo", silencioso: "Sin mensajes"})
    linked = rt._Linked(account_id=aid, user_id=1, client=client, connected=True)
    runtime = rt.WhatsAppRuntime()

    assert await runtime.refresh_group_names(linked) == 2
    assert _names(aid) == {GROUP: "Curso de pagos", OTHER: "Nombre nuevo"}
    assert linked.names[silencioso] == "Sin mensajes"  # listo para su primer mensaje
    assert await runtime.refresh_group_names(linked) == 0  # nada cambió

    client.broken = True
    assert await runtime.refresh_group_names(linked) == 0  # sin respuesta no rompe ni borra
    assert _names(aid)[GROUP] == "Curso de pagos"
