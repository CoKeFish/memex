"""Perfil del dueño y cómo llega a los modelos: el bloque «quién lee» en el contenido de cada
llamada, y el comienzo del documento como contexto de cada tramo siguiente.

Caso de origen (2026-10-01): un acta con el resumen arriba («X: hacer tal cosa») y la
transcripción abajo. Sin saber cómo se llama el dueño, el extractor descartó la tarea suya del
resumen; y el tramo de la transcripción, leído a ciegas, sacó como suyas las de los demás."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from memex.core.owner import OwnerProfile, get_profile, owner_block, set_profile
from memex.db import connection
from memex.llm import ChatMessage, LLMResult, LLMUsage, ResponseFormat
from memex.modules.orchestrator import _DOC_HEAD_CHARS, _only_from_this_part, dry_extract


def test_owner_block_is_empty_without_a_profile() -> None:
    assert owner_block(OwnerProfile()) == ""  # sin perfil nada cambia en ninguna llamada


def test_owner_block_names_the_person_and_what_follows() -> None:
    block = owner_block(OwnerProfile(names=("Ana", "Anita", "Ana María Pérez")))
    assert "Se llama Ana." in block and "También la nombran: Anita, Ana María Pérez." in block
    assert "otra persona" in block  # lo asignado a otro nombre no es de ella
    assert block.endswith("\n\n")
    assert "También" not in owner_block(OwnerProfile(names=("Ana",)))
    assert "Trabaja con Luis" in owner_block(OwnerProfile(about="Trabaja con Luis."))


def test_set_profile_cleans_and_keeps_what_is_not_passed(conn: Any) -> None:
    saved = set_profile(conn, 1, names=["  Ana ", "ana", "", "Anita"], about=" Diseñadora. ")
    assert saved == OwnerProfile(names=("Ana", "Anita"), about="Diseñadora.")
    assert set_profile(conn, 1, about="Otra cosa.").names == ("Ana", "Anita")  # names intactos
    assert get_profile(conn, 1) == OwnerProfile(names=("Ana", "Anita"), about="Otra cosa.")
    with pytest.raises(ValueError, match="a lo sumo"):
        set_profile(conn, 1, names=[f"n{i}" for i in range(9)])
    with pytest.raises(ValueError, match="hasta"):
        set_profile(conn, 1, about="x" * 601)


def test_api_roundtrip(client: Any) -> None:
    # `ficha` = la ficha del dueño en el directorio; sin marcar ninguna, no hay (test_yo.py).
    assert client.get("/owner-profile").json() == {"names": [], "about": "", "ficha": None}
    r = client.put("/owner-profile", json={"names": ["Ana", "Anita"]})
    assert r.status_code == 200
    assert r.json() == {"names": ["Ana", "Anita"], "about": "", "ficha": None}
    r = client.put("/owner-profile", json={"about": "Diseñadora."})
    assert r.json() == {"names": ["Ana", "Anita"], "about": "Diseñadora.", "ficha": None}
    assert client.put("/owner-profile", json={"about": "x" * 601}).status_code == 422


class _Recorder:
    """Guarda lo que se le manda y responde sin items."""

    def __init__(self) -> None:
        self.users: list[str] = []

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str | None = None,
        response_format: ResponseFormat = "text",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult:
        self.users.append(messages[-1].content)
        return LLMResult(
            content='{"items": []}',
            model="fake",
            usage=LLMUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            cost_usd=Decimal(0),
            latency_ms=1,
            finish_reason="stop",
        )


def _doc(source_id: int, body: str) -> int:
    with connection() as c:
        iid = c.execute(
            text(
                "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                "VALUES (1, :s, 'acta', :o, CAST(:p AS JSONB)) RETURNING id"
            ),
            {
                "s": source_id,
                "o": datetime(2026, 9, 27, 20, 0, tzinfo=UTC),
                "p": json.dumps({"subject": "Acta", "body_text": body}),
            },
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO classifications (user_id, inbox_id, tier) VALUES (1, :i, 'individual')"
            ),
            {"i": iid},
        )
        c.execute(
            text(
                "INSERT INTO module_settings (user_id, module_slug, enabled) "
                "VALUES (1, 'finance', TRUE) "
                "ON CONFLICT (user_id, module_slug) DO UPDATE SET enabled = TRUE"
            )
        )
    return int(iid)


def test_every_call_tells_the_model_who_reads(seed_source: dict[str, Any]) -> None:
    iid = _doc(seed_source["id"], "Ana: enviar el informe. Luis: revisar el presupuesto.")
    llm = _Recorder()
    asyncio.run(dry_extract(1, [iid], "finance", client=llm))
    assert "QUIÉN LEE" not in llm.users[0]  # sin perfil, el contenido es el de siempre

    with connection() as c:
        set_profile(c, 1, names=["Ana"])
    asyncio.run(dry_extract(1, [iid], "finance", client=llm))
    assert llm.users[1].startswith("QUIÉN LEE") and "Se llama Ana." in llm.users[1]
    assert llm.users[1].index("QUIÉN LEE") < llm.users[1].index("Mensajes (JSON)")


def test_later_parts_of_a_long_document_carry_its_beginning(seed_source: dict[str, Any]) -> None:
    resumen = "RESUMEN: Ana envía el informe; Luis revisa el presupuesto.\n"
    transcripcion = "".join(
        f"línea {n} de la transcripción, sin decir de quién es nada\n" for n in range(260)
    )
    iid = _doc(seed_source["id"], resumen + transcripcion)
    llm = _Recorder()
    asyncio.run(dry_extract(1, [iid], "finance", client=llm))
    assert len(llm.users) >= 3  # el documento se partió en tramos
    n = len(llm.users)

    first = llm.users[0]
    assert f"PARTE 1 de {n}" in first and '"context"' not in first

    for k, content in enumerate(llm.users[1:], start=2):
        assert f"PARTE {k} de {n}" in content and "extraé SOLO de `text`" in content
        (item,) = json.loads(content.split("Mensajes (JSON):\n", 1)[1])
        # El comienzo del documento acompaña a cada tramo: ahí está quién hace qué.
        assert item["context"].startswith("Asunto: Acta") or "RESUMEN: Ana envía" in item["context"]
        assert "RESUMEN: Ana envía el informe" in item["context"]
        assert len(item["context"]) <= _DOC_HEAD_CHARS
        assert "RESUMEN" not in item["text"]  # el texto del tramo es solo su parte


def test_only_from_this_part_drops_what_was_quoted_from_the_context() -> None:
    head = "PENDIENTES\n[ ] Ana: enviar el informe\n[ ] Revisar el presupuesto"
    tramo = "Ana dijo: el informe lo mando el lunes. Luis: yo llamo   al proveedor."
    items = [
        {"title": "del comienzo", "evidence": "[ ] Revisar el  presupuesto"},  # solo en el comienzo
        {"title": "del tramo", "evidence": "yo llamo al proveedor"},  # espacios distintos: igual
        {"title": "sin cita", "evidence": ""},
        {"title": "cita inventada", "evidence": "no está en ningún lado"},
    ]
    kept = [i["title"] for i in _only_from_this_part(items, tramo, head)]
    assert kept == ["del tramo", "sin cita", "cita inventada"]


class _SameAnswer(_Recorder):
    """Responde siempre lo mismo: un item citado del comienzo y otro citado de una línea."""

    def __init__(self, iid: int) -> None:
        super().__init__()
        base = {"source_inbox_ids": [iid], "direction": "egreso", "currency": "USD"}
        self.answer = json.dumps(
            {
                "items": [
                    {**base, "amount": 10, "counterparty": "Uno", "evidence": "RESUMEN: pago 10"},
                    {**base, "amount": 20, "counterparty": "Dos", "evidence": "línea 200 del"},
                ]
            }
        )

    async def complete(self, messages: Sequence[ChatMessage], **kwargs: Any) -> LLMResult:
        result = await super().complete(messages, **kwargs)
        return replace(result, content=self.answer)


def test_what_a_later_part_copies_from_the_beginning_is_not_extracted_twice(
    seed_source: dict[str, Any],
) -> None:
    cuerpo = "".join(f"línea {n} del extracto, un renglón cualquiera\n" for n in range(260))
    iid = _doc(seed_source["id"], "RESUMEN: pago 10 a Uno.\n" + cuerpo)
    llm = _SameAnswer(iid)
    dry = asyncio.run(dry_extract(1, [iid], "finance", client=llm))
    n = len(llm.users)
    assert n >= 3
    por_contraparte = [i.model_dump(mode="json")["counterparty"] for i in dry.items]
    # El del comienzo sale UNA vez (de la parte 1); el otro, citado de un renglón, de cada parte.
    assert por_contraparte.count("Uno") == 1 and por_contraparte.count("Dos") == n
