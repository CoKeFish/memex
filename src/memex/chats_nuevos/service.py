"""Descubrir los grupos nuevos de cada cuenta y registrar lo que el dueño decide."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.db import connection
from memex.ingestors.telegram.client import TelegramClientWrapper
from memex.ingestors.telegram.config import TelegramConfig
from memex.logging import get_logger
from memex.sources.resolver import build_resolved_env

_log = get_logger("memex.chats_nuevos")

#: Botón → modo del chat en la allowlist (`sources.config.allowed_chats[].mode`).
MODO_DE: dict[str, str] = {"cercano": "intimo", "abierto": "anuncios"}
DECISIONES = (*MODO_DE, "no")


@dataclass(frozen=True)
class Cuenta:
    account_id: int
    plataforma: str  # telegram | whatsapp
    source_id: int
    config: dict[str, Any]


@dataclass(frozen=True)
class Registrado:
    """Lo que quedó tras decidir; con `source_id`, el chat entró a la allowlist de esa fuente."""

    plataforma: str
    account_id: int
    chat_id: str
    nombre: str
    decision: str
    source_id: int | None


def cuentas(conn: Connection, user_id: int) -> list[Cuenta]:
    rows = conn.execute(
        text(
            "SELECT DISTINCT ON (s.account_id) s.account_id, s.type, s.id, s.config "
            "FROM sources s WHERE s.user_id = :uid AND s.type IN ('telegram', 'whatsapp') "
            "AND s.account_id IS NOT NULL ORDER BY s.account_id, s.id"
        ),
        {"uid": user_id},
    ).all()
    return [Cuenta(int(a), str(t), int(s), dict(c or {})) for a, t, s, c in rows]


def _permitidos(cfg: dict[str, Any]) -> set[str]:
    return {str(c.get("chat_id")) for c in cfg.get("allowed_chats") or [] if isinstance(c, dict)}


async def grupos_telegram(conn: Connection, user_id: int, cuenta: Cuenta) -> dict[str, str]:
    """chat_id → nombre de los grupos (no canales ni chats privados) de la cuenta."""
    env = build_resolved_env(
        conn,
        user_id=user_id,
        source_type="telegram",
        cfg=cuenta.config,
        account_id=cuenta.account_id,
    )
    cfg = TelegramConfig.from_source_config(cuenta.config, env)
    out: dict[str, str] = {}
    async with TelegramClientWrapper(cfg) as tc:
        async for d in tc.iter_dialogs():
            if d.is_group:
                out[str(int(d.id))] = str(d.name or "")
    return out


def grupos_whatsapp(conn: Connection, cuenta: Cuenta) -> dict[str, str]:
    rows = conn.execute(
        text("SELECT jid, name FROM whatsapp_chats WHERE account_id = :aid AND kind = 'group'"),
        {"aid": cuenta.account_id},
    ).all()
    return {str(j): str(n or "") for j, n in rows}


def anotar(
    conn: Connection, user_id: int, cuenta: Cuenta, grupos: dict[str, str]
) -> list[dict[str, Any]]:
    """Anota los grupos que no estaban; devuelve los que quedaron `pendiente`. La primera pasada
    de una cuenta los anota todos como `previo` (no se pregunta por lo que ya estaba), y uno que
    ya está en la allowlist tampoco se pregunta. Por un grupo cuyo nombre todavía no se conoce NO
    se pregunta: se anota (y se pregunta) en la pasada en que ya tenga nombre. Uno ya anotado toma
    el nombre nuevo si cambió o si antes no lo tenía."""
    vistos = {
        str(c): (int(i), str(n))
        for c, i, n in conn.execute(
            text("SELECT chat_id, id, nombre FROM chats_conocidos WHERE account_id = :aid"),
            {"aid": cuenta.account_id},
        ).all()
    }
    primera = not vistos
    permitidos = _permitidos(cuenta.config)
    nuevos: list[dict[str, Any]] = []
    for chat_id, nombre in grupos.items():
        visto = vistos.get(chat_id)
        if visto is not None:
            if nombre and nombre != visto[1]:
                conn.execute(
                    text("UPDATE chats_conocidos SET nombre = :nombre WHERE id = :id"),
                    {"nombre": nombre, "id": visto[0]},
                )
            continue
        decision = "previo" if primera or chat_id in permitidos else "pendiente"
        if decision == "pendiente" and not nombre:
            continue
        row = (
            conn.execute(
                text(
                    "INSERT INTO chats_conocidos "
                    "(user_id, account_id, plataforma, chat_id, nombre, decision) "
                    "VALUES (:uid, :aid, :pl, :chat, :nombre, :dec) "
                    "ON CONFLICT (account_id, chat_id) DO NOTHING "
                    "RETURNING id, plataforma, chat_id, nombre, visto_at"
                ),
                {
                    "uid": user_id,
                    "aid": cuenta.account_id,
                    "pl": cuenta.plataforma,
                    "chat": chat_id,
                    "nombre": nombre,
                    "dec": decision,
                },
            )
            .mappings()
            .first()
        )
        if row is not None and decision == "pendiente":
            nuevos.append(dict(row))
    return nuevos


async def descubrir(user_id: int) -> list[dict[str, Any]]:
    """Una pasada por todas las cuentas de chat; devuelve los grupos nuevos por preguntar. Una
    cuenta que falla (sesión vencida) no frena a las demás."""
    with connection() as conn:
        todas = cuentas(conn, user_id)
    nuevos: list[dict[str, Any]] = []
    for c in todas:
        try:
            with connection() as conn:
                grupos = (
                    await grupos_telegram(conn, user_id, c)
                    if c.plataforma == "telegram"
                    else grupos_whatsapp(conn, c)
                )
            with connection() as conn:
                nuevos += anotar(conn, user_id, c, grupos)
        except Exception as e:
            _log.warning(
                "chats_nuevos.cuenta_fallo",
                account_id=c.account_id,
                plataforma=c.plataforma,
                error=f"{type(e).__name__}: {e}"[:300],
            )
    if nuevos:
        _log.info("chats_nuevos.encontrados", user_id=user_id, n=len(nuevos))
    return nuevos


def pendientes(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    rows = (
        conn.execute(
            text(
                "SELECT id, plataforma, chat_id, nombre, visto_at FROM chats_conocidos "
                "WHERE user_id = :uid AND decision = 'pendiente' ORDER BY visto_at DESC"
            ),
            {"uid": user_id},
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]


def decidir(conn: Connection, user_id: int, chat_row_id: int, decision: str) -> Registrado:
    """Guarda la decisión y, si es cercano/abierto, suma el chat a la allowlist de su fuente con
    ese modo. Idempotente: decidir de nuevo cambia el modo, no duplica la entrada."""
    if decision not in DECISIONES:
        raise ValueError(f"decisión inválida: {decision!r}")
    row = (
        conn.execute(
            text(
                "UPDATE chats_conocidos SET decision = :dec, decidido_at = NOW() "
                "WHERE id = :id AND user_id = :uid "
                "RETURNING plataforma, account_id, chat_id, nombre"
            ),
            {"dec": decision, "id": chat_row_id, "uid": user_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise LookupError(f"chat {chat_row_id} no encontrado")
    plataforma, account_id = str(row["plataforma"]), int(row["account_id"])
    chat_id, nombre = str(row["chat_id"]), str(row["nombre"])
    source_id: int | None = None
    if decision in MODO_DE:
        source_id = _sumar_a_la_allowlist(conn, plataforma, account_id, chat_id, nombre, decision)
    _log.info(
        "chats_nuevos.decidido",
        plataforma=plataforma,
        account_id=account_id,
        decision=decision,
        source_id=source_id,
    )
    return Registrado(plataforma, account_id, chat_id, nombre, decision, source_id)


def _sumar_a_la_allowlist(
    conn: Connection, plataforma: str, account_id: int, chat_id: str, nombre: str, decision: str
) -> int:
    src = (
        conn.execute(
            text(
                "SELECT id, config FROM sources WHERE account_id = :aid AND type = :t "
                "ORDER BY id LIMIT 1"
            ),
            {"aid": account_id, "t": plataforma},
        )
        .mappings()
        .first()
    )
    if src is None:
        raise LookupError(f"la cuenta {account_id} no tiene fuente de {plataforma}")
    modo = MODO_DE[decision]
    chats = [
        c
        for c in (dict(src["config"] or {}).get("allowed_chats") or [])
        if isinstance(c, dict) and str(c.get("chat_id")) != chat_id
    ]
    if plataforma == "telegram":
        chats.append(
            {
                "chat_id": int(chat_id),
                "mode": modo,
                "topic_ids": None,
                "priority": False,
                "streaming": False,
            }
        )
    else:
        chats.append({"chat_id": chat_id, "name": nombre, "mode": modo, "since": None})
    conn.execute(
        text(
            "UPDATE sources SET config = COALESCE(config, '{}'::jsonb) || "
            "jsonb_build_object('allowed_chats', CAST(:chats AS JSONB)) WHERE id = :sid"
        ),
        {"sid": int(src["id"]), "chats": json.dumps(chats)},
    )
    return int(src["id"])
