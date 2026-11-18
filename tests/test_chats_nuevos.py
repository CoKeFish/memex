"""Grupos nuevos: la primera pasada no pregunta, uno que aparece después sí; decidir lo registra."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from memex.chats_nuevos import service
from memex.db import connection
from memex.notifications.producers import ProducerContext, chats_nuevos


def _cuenta(plataforma: str, allowed: list[dict[str, Any]] | None = None) -> service.Cuenta:
    with connection() as c:
        aid = int(
            c.execute(
                text(
                    "INSERT INTO accounts (user_id, alias, provider, kind) "
                    "VALUES (1, :p, :p, 'chat') RETURNING id"
                ),
                {"p": plataforma},
            ).scalar_one()
        )
        cfg = {"allowed_chats": allowed or []}
        sid = int(
            c.execute(
                text(
                    "INSERT INTO sources (user_id, name, type, account_id, config) "
                    "VALUES (1, :n, :t, :aid, CAST(:cfg AS JSONB)) RETURNING id"
                ),
                {"n": f"{plataforma}-{aid}", "t": plataforma, "aid": aid, "cfg": json.dumps(cfg)},
            ).scalar_one()
        )
    return service.Cuenta(aid, plataforma, sid, cfg)


def _anotar(cuenta: service.Cuenta, grupos: dict[str, str]) -> list[str]:
    with connection() as c:
        return [str(r["nombre"]) for r in service.anotar(c, 1, cuenta, grupos)]


def _config(source_id: int) -> dict[str, Any]:
    with connection() as c:
        return dict(
            c.execute(
                text("SELECT config FROM sources WHERE id = :s"), {"s": source_id}
            ).scalar_one()
        )


def test_la_primera_pasada_no_pregunta_y_lo_nuevo_si() -> None:
    tg = _cuenta("telegram", [{"chat_id": -300, "mode": "intimo"}])
    assert _anotar(tg, {"-100": "Curso", "-200": "Amigos"}) == []  # ya estaban
    nuevos = _anotar(tg, {"-100": "Curso", "-200": "Amigos", "-300": "Equipo", "-400": "Viaje"})
    assert nuevos == ["Viaje"]  # «Equipo» ya se lee (allowlist): no se pregunta
    assert _anotar(tg, {"-400": "Viaje"}) == []  # se pregunta una sola vez
    with connection() as c:
        assert [p["nombre"] for p in service.pendientes(c, 1)] == ["Viaje"]


def test_por_un_grupo_sin_nombre_no_se_pregunta_hasta_conocerlo() -> None:
    wa = _cuenta("whatsapp")
    _anotar(wa, {"x@g.us": "previo"})
    assert _anotar(wa, {"123@g.us": ""}) == []  # todavía no se sabe cómo se llama
    with connection() as c:
        assert service.pendientes(c, 1) == []
    assert _anotar(wa, {"123@g.us": "Curso de pagos"}) == ["Curso de pagos"]
    assert _anotar(wa, {"123@g.us": "Curso de pagos"}) == []  # una sola vez


def test_un_grupo_ya_anotado_toma_el_nombre_cuando_aparece_o_cambia() -> None:
    wa = _cuenta("whatsapp")
    _anotar(wa, {"x@g.us": "previo"})
    with connection() as c:  # anotado sin nombre por una versión anterior
        c.execute(
            text(
                "INSERT INTO chats_conocidos (user_id, account_id, plataforma, chat_id, decision) "
                "VALUES (1, :aid, 'whatsapp', '123@g.us', 'pendiente')"
            ),
            {"aid": wa.account_id},
        )
    assert _anotar(wa, {"123@g.us": "Curso de pagos"}) == []  # ya se había preguntado
    with connection() as c:
        assert [p["nombre"] for p in service.pendientes(c, 1)] == ["Curso de pagos"]
    _anotar(wa, {"123@g.us": "Curso de pagos 2026"})
    _anotar(wa, {"123@g.us": ""})  # un nombre vacío no borra el que hay
    with connection() as c:
        assert [p["nombre"] for p in service.pendientes(c, 1)] == ["Curso de pagos 2026"]


def test_decidir_suma_el_grupo_a_la_allowlist_con_su_modo() -> None:
    tg = _cuenta("telegram", [{"chat_id": -100, "mode": "anuncios"}])
    wa = _cuenta("whatsapp")
    _anotar(tg, {"-1": "previo"})
    _anotar(wa, {"x@g.us": "previo"})
    _anotar(tg, {"-400": "Viaje"})
    _anotar(wa, {"123@g.us": "Familia", "456@g.us": "Ventas"})
    with connection() as c:
        ids = {str(p["nombre"]): int(p["id"]) for p in service.pendientes(c, 1)}
        r = service.decidir(c, 1, ids["Viaje"], "abierto")
        assert r.source_id == tg.source_id
        service.decidir(c, 1, ids["Viaje"], "cercano")  # cambiar de idea no duplica
        service.decidir(c, 1, ids["Familia"], "cercano")
        assert service.decidir(c, 1, ids["Ventas"], "no").source_id is None
        assert service.pendientes(c, 1) == []
        with pytest.raises(ValueError):
            service.decidir(c, 1, ids["Ventas"], "quizas")

    chats = _config(tg.source_id)["allowed_chats"]
    assert [(x["chat_id"], x["mode"]) for x in chats] == [(-100, "anuncios"), (-400, "intimo")]
    wa_chats = _config(wa.source_id)["allowed_chats"]
    assert [(x["chat_id"], x["name"], x["mode"]) for x in wa_chats] == [
        ("123@g.us", "Familia", "intimo")
    ]


@pytest.mark.asyncio
async def test_el_productor_pregunta_con_botones(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _cuenta("telegram")
    _anotar(tg, {"-1": "previo"})
    _anotar(tg, {"-400": "Viaje de estudio"})

    async def sin_red(user_id: int) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr("memex.chats_nuevos.service.descubrir", sin_red)
    with connection() as c:
        drafts = await chats_nuevos.produce(
            ProducerContext(c, 1, datetime.now(UTC), {"cada_minutos": 30})
        )
    assert len(drafts) == 1
    d = drafts[0]
    assert "Viaje de estudio" in d.title and d.dedup_key.startswith("chat_nuevo:")
    assert [a[0] for a in d.facts["acciones"]] == ["Cercano", "Abierto", "No"]
    assert d.facts["acciones"][1][1] == f"memex:chat:{d.facts['chat_conocido_id']}:abierto"


def test_api_decide_y_descarta_el_aviso(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from memex.api.routers import chats_nuevos as router

    traidos: list[Any] = []

    async def traer(user_id: int, r: Any) -> None:
        traidos.append(r)

    monkeypatch.setattr(router, "_traer", traer)
    tg = _cuenta("telegram")
    _anotar(tg, {"-1": "previo"})
    _anotar(tg, {"-400": "Viaje"})
    lista = client.get("/chats-nuevos").json()["chats"]
    assert [x["nombre"] for x in lista] == ["Viaje"]
    cid = lista[0]["id"]
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO notifications (user_id, kind, severity, title, body, dedup_key) "
                "VALUES (1, 'chats.nuevo', 'info', 't', 'b', :k)"
            ),
            {"k": f"chat_nuevo:{cid}"},
        )

    r = client.post(f"/chats-nuevos/{cid}/decision", json={"decision": "abierto"})
    assert r.status_code == 200
    assert r.json()["mensaje"] == "Listo: registré «Viaje» de Telegram como abierto."
    assert [t.chat_id for t in traidos] == ["-400"]
    with connection() as c:
        descartado = c.execute(
            text("SELECT dismissed_at IS NOT NULL FROM notifications WHERE dedup_key = :k"),
            {"k": f"chat_nuevo:{cid}"},
        ).scalar_one()
    assert descartado
    assert client.get("/chats-nuevos").json()["chats"] == []
    assert client.post("/chats-nuevos/999999/decision", json={"decision": "no"}).status_code == 404
