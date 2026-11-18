"""WhatsApp caído: la alerta de observabilidad (`compute_alerts`) y el handler del runtime que
registra que WhatsApp rechazó la versión del cliente (quedó mudo 5 días sin aviso, 2026-11-02)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from neonize.aioze.events import ClientOutdatedEv
from sqlalchemy import text

from memex.core.alerts import compute_alerts
from memex.db import connection
from memex.whatsapp import store
from memex.whatsapp.runtime import CLIENT_OUTDATED_ERROR, WhatsAppRuntime, _Linked


def _new_account() -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO accounts (user_id, alias, provider, kind, metadata) "
                    "VALUES (1, :alias, 'whatsapp', 'chat', '{}'::jsonb) RETURNING id"
                ),
                {"alias": f"wa-{uuid4().hex[:6]}"},
            ).scalar_one()
        )


def _link(aid: int, status: str, hace_horas: float, error: str | None = None) -> None:
    with connection() as c:
        store.upsert_link(c, 1, aid, status=status, last_error=error)
        c.execute(
            text("UPDATE whatsapp_links SET last_event_at = :t WHERE account_id = :a"),
            {"t": datetime.now(UTC) - timedelta(hours=hace_horas), "a": aid},
        )


def _alertas() -> list[dict[str, Any]]:
    with connection() as c:
        return [a for a in compute_alerts(c, 1) if a["kind"] == "whatsapp-down"]


def test_vinculado_no_avisa() -> None:
    _link(_new_account(), "vinculado", 100)
    assert _alertas() == []


def test_corte_breve_no_avisa() -> None:
    """whatsmeow reconecta solo tras un corte de red: un rato desconectado no es noticia."""
    _link(_new_account(), "desconectado", 1)
    assert _alertas() == []


def test_desconectado_hace_horas_avisa_con_la_causa() -> None:
    aid = _new_account()
    _link(aid, "desconectado", 20, error=CLIENT_OUTDATED_ERROR)
    (a,) = _alertas()
    assert a["severity"] == "critica"
    assert a["title"] == "WhatsApp desconectado hace 20 h"
    assert "neonize" in a["detail"]
    assert a["deep_link"] == "/cuenta"
    assert a["dedup"].startswith(f"whatsapp-down-{aid}:")


def test_desconectado_pocas_horas_es_alta() -> None:
    _link(_new_account(), "desconectado", 5)
    (a,) = _alertas()
    assert a["severity"] == "alta"


def test_sesion_cerrada_avisa_de_una() -> None:
    _link(_new_account(), "cerrado", 0)
    (a,) = _alertas()
    assert a["severity"] == "critica"
    assert a["title"].startswith("WhatsApp con la sesión cerrada")


class _Client:
    """Doble del cliente neonize: solo guarda los handlers por clase de evento."""

    def __init__(self) -> None:
        self.handlers: dict[Any, Any] = {}

    def event(self, cls: Any) -> Any:
        def deco(fn: Any) -> Any:
            self.handlers[cls] = fn
            return fn

        return deco


@pytest.mark.asyncio
async def test_cliente_desactualizado_queda_registrado() -> None:
    """«Client outdated (405)» antes solo salía por el stderr de Go: ahora el vínculo queda
    `desconectado` con la causa, y la alerta de arriba lo cuenta."""
    aid = _new_account()
    _link(aid, "vinculado", 0)
    client = _Client()
    linked = _Linked(account_id=aid, user_id=1, client=client, connected=True)
    WhatsAppRuntime()._register_handlers(linked)

    await client.handlers[ClientOutdatedEv](client, object())

    assert linked.connected is False
    with connection() as c:
        row = c.execute(
            text("SELECT status, last_error FROM whatsapp_links WHERE account_id = :a"),
            {"a": aid},
        ).one()
    assert tuple(row) == ("desconectado", CLIENT_OUTDATED_ERROR)
