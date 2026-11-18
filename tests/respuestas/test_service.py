"""Corrida de respuestas con un LLM falso: qué entra, qué ya estaba respondido, el registro y el
cierre cuando aparece la respuesta."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from memex.db import connection
from memex.llm import ChatMessage, LLMResult
from memex.llm.client import LLMUsage, ResponseFormat
from memex.respuestas import service

AHORA = datetime.now(UTC)
BORRADOR = "Hola,\n\nAdjunto la ficha. Pasaporte: [número].\n\nMateo"


class FakeJuez:
    """Requiere respuesta si el mensaje a evaluar menciona «ficha»; cuenta llamadas."""

    def __init__(self) -> None:
        self.calls = 0
        self.prompts: list[str] = []

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str | None = None,
        response_format: ResponseFormat = "text",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult:
        self.calls += 1
        prompt = messages[-1].content
        self.prompts.append(prompt)
        evaluar = prompt.rsplit("EL MENSAJE A EVALUAR", 1)[-1]
        sí = "ficha" in evaluar.lower()
        content = json.dumps(
            {
                "requiere_respuesta": sí,
                "motivo": "piden la ficha" if sí else "solo informa",
                "pide": "La ficha de registro con tus datos" if sí else "",
                "plazo": (AHORA + timedelta(days=3)).date().isoformat() if sí else None,
                "urgencia": "alta" if sí else "normal",
                "asunto": "Re: Ficha de registro" if sí else "",
                "borrador": BORRADOR if sí else "",
                "faltan": ["número de pasaporte"] if sí else [],
            }
        )
        return LLMResult(
            content=content,
            model="fake",
            usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            cost_usd=Decimal("0"),
            latency_ms=1,
            finish_reason="stop",
        )


def _source(tipo: str, name: str) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO sources (user_id, name, type, config) "
                    "VALUES (1, :n, :t, '{}'::jsonb) RETURNING id"
                ),
                {"n": name, "t": tipo},
            ).scalar_one()
        )


def _msg(sid: int, eid: str, payload: dict[str, Any], *, hace: timedelta) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    "VALUES (1, :s, :e, :t, CAST(:p AS JSONB)) RETURNING id"
                ),
                {"s": sid, "e": eid, "t": AHORA - hace, "p": json.dumps(payload)},
            ).scalar_one()
        )


def _correo(mid: str, de: str, asunto: str, cuerpo: str, **kw: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        "from": {"email": de, "name": de.split("@")[0]},
        "to": [{"email": "yo@gmail.com"}],
        "cc": [],
        "subject": asunto,
        "body_text": cuerpo,
        "message_id": mid,
        "references": [],
    }
    p.update(kw)
    return p


def _filas() -> dict[int, tuple[str, str]]:
    with connection() as c:
        return {
            int(r[0]): (str(r[1]), str(r[2]))
            for r in c.execute(text("SELECT inbox_id, status, via FROM mod_respuestas")).all()
        }


def _sembrar() -> dict[str, int]:
    gmail = _source("imap", "gmail-1")
    wa = _source("whatsapp", "wa")
    ids: dict[str, int] = {}
    # Lo que la persona escribió: define sus correos y le responde a la agencia.
    ids["mio"] = _msg(
        gmail,
        "e-mio",
        _correo(
            "resp@gmail.com",
            "yo@gmail.com",
            "Re: Verificación",
            "Sí, está bien.",
            is_self=True,
            in_reply_to="<verif@agencia.com>",
            to=[{"email": "agente@agencia.com"}],
        ),
        hace=timedelta(days=2),
    )
    ids["verif"] = _msg(
        gmail,
        "e-verif",
        _correo("verif@agencia.com", "agente@agencia.com", "Verificación", "¿Están bien?"),
        hace=timedelta(days=3),
    )
    ids["ficha"] = _msg(
        gmail,
        "e-ficha",
        _correo(
            "<ficha@hostel.com>", "lisbon@hostel.com", "Ficha de registro", "Envíanos la ficha"
        ),
        hace=timedelta(days=1),
    )
    ids["aviso"] = _msg(
        gmail,
        "e-aviso",
        _correo("aviso@hostel.com", "lisbon@hostel.com", "Tu estadía", "Te esperamos el 24."),
        hace=timedelta(hours=20),
    )
    ids["boletin"] = _msg(
        gmail,
        "e-bol",
        _correo("b@x.com", "news@tienda.com", "Ofertas", "Compra ya", list_unsubscribe="<x>"),
        hace=timedelta(hours=5),
    )
    ids["viejo"] = _msg(
        gmail,
        "e-viejo",
        _correo("v@x.com", "otra@x.com", "Ficha vieja", "ficha"),
        hace=timedelta(days=40),
    )
    privado: dict[str, Any] = {
        "chat_id": "c1",
        "chat_kind": "user",
        "chat_title": "Juan",
        "sender": {"display_name": "Juan", "is_self": False},
    }
    ids["chat1"] = _msg(
        wa,
        "w1",
        {**privado, "text": "hola", "message_id": "w1"},
        hace=timedelta(hours=3),
    )
    ids["chat2"] = _msg(
        wa,
        "w2",
        {**privado, "text": "¿me mandas la ficha?", "message_id": "w2"},
        hace=timedelta(hours=2),
    )
    ids["grupo"] = _msg(
        wa,
        "w3",
        {
            "chat_id": "g1",
            "chat_kind": "group",
            "chat_title": "Grupo",
            "sender": {"display_name": "Ana", "is_self": False},
            "text": "alguien vio la ficha?",
            "message_id": "w3",
        },
        hace=timedelta(hours=2),
    )
    return ids


def test_corrida_registra_lo_dirigido_y_salta_lo_respondido() -> None:
    ids = _sembrar()
    juez = FakeJuez()
    st = asyncio.run(service.run(1, client=juez, ahora=AHORA))

    filas = _filas()
    # La agencia ya tuvo respuesta: se registra sin llamar al modelo.
    assert filas[ids["verif"]] == ("respondida", "directo")
    # Piden la ficha → pendiente; el aviso no pide nada → no_requiere.
    assert filas[ids["ficha"]] == ("pendiente", "directo")
    assert filas[ids["aviso"]][0] == "no_requiere"
    # El chat privado es UN turno: el último mensaje se juzga y el anterior queda cubierto.
    assert filas[ids["chat2"]] == ("pendiente", "privado")
    assert filas[ids["chat1"]][0] == "no_requiere"
    # Boletín, mensaje viejo, propio y charla de grupo ni se evalúan.
    for k in ("boletin", "viejo", "mio", "grupo"):
        assert ids[k] not in filas, k
    assert juez.calls == 3  # ficha, aviso, chat
    assert (st.pendientes, st.no_requiere, st.ya_respondidas) == (2, 1, 1)

    # Idempotente: lo evaluado no se vuelve a pagar.
    asyncio.run(service.run(1, client=juez, ahora=AHORA))
    assert juez.calls == 3

    with connection() as c:
        pend = service.pendientes(c, 1)
    ficha = next(p for p in pend if p["inbox_id"] == ids["ficha"])
    assert ficha["pide"].startswith("La ficha")
    assert ficha["urgencia"] == "alta"
    assert ficha["faltan"] == ["número de pasaporte"]
    assert "[número]" in ficha["borrador"]


def test_al_aparecer_la_respuesta_se_cierra() -> None:
    ids = _sembrar()
    asyncio.run(service.run(1, client=FakeJuez(), ahora=AHORA))
    gmail = _source("imap", "gmail-2")
    _msg(
        gmail,
        "e-resp-ficha",
        _correo(
            "r2@gmail.com",
            "yo@gmail.com",
            "Re: Ficha de registro",
            "Adjunta.",
            is_self=True,
            references=["<ficha@hostel.com>"],
            to=[{"email": "lisbon@hostel.com"}],
        ),
        hace=timedelta(minutes=1),
    )
    with connection() as c:
        assert service.cerrar_respondidas(c, 1) == 1
    assert _filas()[ids["ficha"]][0] == "respondida"


def test_marcar_desde_la_app() -> None:
    ids = _sembrar()
    asyncio.run(service.run(1, client=FakeJuez(), ahora=AHORA))
    with connection() as c:
        rid = int(
            c.execute(
                text("SELECT id FROM mod_respuestas WHERE inbox_id = :i"), {"i": ids["ficha"]}
            ).scalar_one()
        )
        assert service.marcar(c, 1, rid, "descartada")
        assert all(p["id"] != rid for p in service.pendientes(c, 1))
        assert service.marcar(c, 1, rid, "pendiente")
        assert any(p["id"] == rid for p in service.pendientes(c, 1))


def test_parse_juicio_saneado() -> None:
    assert service.parse_juicio("no es json") is None
    assert service.parse_juicio('{"motivo": "x"}') is None
    j = service.parse_juicio(
        'basura {"requiere_respuesta": true, "plazo": "2026-13-40", "urgencia": "YA"} fin'
    )
    assert j is not None and j.requiere and j.plazo is None and j.urgencia == "normal"


def test_un_hilo_de_correo_es_un_turno() -> None:
    _sembrar()  # define los correos de la persona
    gmail = _source("imap", "gmail-3")
    pide = _msg(
        gmail,
        "h1",
        _correo("<p1@agencia.com>", "diego@agencia.com", "Verificación", "Confirma la ficha"),
        hace=timedelta(hours=5),
    )
    sigue = _msg(
        gmail,
        "h2",
        _correo(
            "<p2@agencia.com>",
            "diego@agencia.com",
            "Re: Verificación",
            "Tu itinerario",
            in_reply_to="<p1@agencia.com>",
        ),
        hace=timedelta(hours=4),
    )
    cierra = _msg(
        gmail,
        "h3",
        _correo(
            "<p3@agencia.com>",
            "diego@agencia.com",
            "Re: Verificación",
            "Listo, emitido.",
            in_reply_to="<p2@agencia.com>",
        ),
        hace=timedelta(hours=3),
    )
    juez = FakeJuez()
    asyncio.run(service.run(1, client=juez, ahora=AHORA))
    hilo = [x for x in juez.prompts if "Listo, emitido" in x]
    assert len(hilo) == 1 and juez.calls == 4  # el hilo es una llamada (más las 3 de _sembrar)
    assert "Confirma la ficha" in hilo[0]  # con los anteriores de contexto
    filas = _filas()
    assert filas[cierra][0] == "no_requiere"
    assert filas[pide][0] == filas[sigue][0] == "no_requiere"


def test_rehacer_vuelve_a_juzgar_sin_tocar_lo_marcado() -> None:
    ids = _sembrar()
    juez = FakeJuez()
    asyncio.run(service.run(1, client=juez, ahora=AHORA))
    with connection() as c:
        rid = int(
            c.execute(
                text("SELECT id FROM mod_respuestas WHERE inbox_id = :i"), {"i": ids["chat2"]}
            ).scalar_one()
        )
        service.marcar(c, 1, rid, "descartada")
    asyncio.run(service.run(1, client=juez, ahora=AHORA, rehacer=True))
    assert juez.calls == 3 + 2  # ficha y aviso otra vez; el chat descartado no
    assert _filas()[ids["chat2"]][0] == "descartada"
    assert _filas()[ids["verif"]][0] == "respondida"


def test_chats_estrictos_grupo_cercano_y_lo_viejo_no() -> None:
    _sembrar()
    with connection() as c:
        equipo = int(
            c.execute(
                text(
                    "INSERT INTO sources (user_id, name, type, config) "
                    "VALUES (1, 'tg', 'telegram', "
                    """'{"allowed_chats": [{"chat_id": "eq", "mode": "intimo"}]}'::jsonb) """
                    "RETURNING id"
                )
            ).scalar_one()
        )

    def grupo(chat: str, eid: str, hace: timedelta) -> int:
        return _msg(
            equipo,
            eid,
            {
                "chat_id": chat,
                "chat_kind": "group",
                "chat_title": chat,
                "sender": {"display_name": "Ana", "is_self": False},
                "text": "Mateo, ¿me mandas la ficha?",
                "message_id": eid,
            },
            hace=hace,
        )

    cercano = grupo("eq", "t1", timedelta(hours=2))  # el equipo: lo lee entero
    abierto = grupo("comunidad", "t2", timedelta(hours=2))
    viejo = grupo("otra", "t3", timedelta(days=5))  # en un chat, hace días ya no se contesta
    with connection() as c:
        persona = service.cargar_persona(c, 1, AHORA - timedelta(days=14))
        persona = dataclasses.replace(persona, nombres=frozenset({"Mateo"}))
        ids = {
            k.inbox_id
            for k in service.candidatos(
                c, 1, persona, desde=AHORA - timedelta(days=14), ahora=AHORA
            )
        }
    assert abierto in ids
    assert cercano not in ids and viejo not in ids
