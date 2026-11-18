"""Orquestador de extracción contra la DB (sembrada), con un LLM falso (sin red).

Cubre: camino feliz, short-circuit del ruteo (1 módulo → sin LLM de ruteo), idempotencia,
descarte por atribución, pre-filtro consumes_kinds, módulo deshabilitado, best-effort, split de
ruteo en chunks (Etapa A) y extracción agrupada grouped/all (Etapa B).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from memex.core.deadletter import MAX_WORK_ATTEMPTS, STAGE_EXTRACT, list_review, requeue
from memex.db import connection
from memex.llm import ChatMessage, LLMError, LLMQuotaError, LLMResult, LLMUsage, ResponseFormat
from memex.modules.calendar.module import CalendarModule
from memex.modules.finance.module import FinanceModule
from memex.modules.grouping import GROUPED_SYSTEM_PROMPT
from memex.modules.orchestrator import run_extraction
from memex.modules.routing import ROUTING_SYSTEM_PROMPT
from memex.semantic.embedder import FixedEmbedder, use_embedder
from memex.semantic.fichas import FICHA_INSTRUCTIONS, SLUG_INBOX, read_fichas

#: Marcador que precede al JSON de mensajes en TODOS los prompts (ruteo, agrupado, per_module).
_MESSAGES_MARKER = "Mensajes (JSON):\n"
#: system prompt de extracción per-module → slug (para que el fake emita el schema correcto).
_PROMPT_TO_SLUG = {
    FinanceModule.extraction_prompt: "finance",
    CalendarModule.extraction_prompt: "calendar",
}


def _item(slug: str, msg: dict[str, Any], bogus: int | None) -> dict[str, Any]:
    """Un item válido para el schema de `slug`, atribuido a `msg` (o a `bogus` si se fuerza)."""
    sid = bogus if bogus is not None else msg["id"]
    if slug == "calendar":
        return {
            "source_inbox_ids": [sid],
            "title": "Evento de prueba",
            "starts_on": "2026-06-01",
            "evidence": msg["text"],
        }
    return {
        "source_inbox_ids": [sid],
        "amount": f"{sid}.00",  # distinto por mensaje → vértices distintos (v2 no los colapsa)
        "currency": "ARS",
        "counterparty": "Test",
        "occurred_on": None,
        "description": "gasto de prueba",
        "evidence": msg["text"],
    }


class FakeExtractLLM:
    """Satisface LLMClient. Ramifica por el system prompt: ruteo → `{"modules":[...]}`; agrupado →
    `{"<slug>":[items]}`; per_module → `{"items":[...]}` con el schema del módulo.

    - `bogus_id`: cita un id fuera del lote (alucinación) en vez de los reales.
    - `empty`: devuelve content vacío (en CUALQUIER llamada).
    - `truncated`: emite `finish_reason="length"` (cortada por max_tokens), con content válido.
    - `fail_on_call`: lanza LLMError en la N-ésima llamada.
    - `quota_on_call`: lanza LLMQuotaError (402) en la N-ésima llamada (saldo agotado → aborta).
    - `route_choose`: slugs que el router elige (None = todos los del chunk).
    """

    def __init__(
        self,
        *,
        bogus_id: int | None = None,
        empty: bool = False,
        truncated: bool = False,
        fail_on_call: int | None = None,
        quota_on_call: int | None = None,
        route_choose: list[str] | None = None,
    ) -> None:
        self.calls = 0
        self._bogus = bogus_id
        self._empty = empty
        self._truncated = truncated
        self._fail_on = fail_on_call
        self._quota_on = quota_on_call
        self._route_choose = route_choose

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
        if self._fail_on is not None and self.calls == self._fail_on:
            raise LLMError(500, "boom")
        if self._quota_on is not None and self.calls == self._quota_on:
            raise LLMQuotaError(402, "insufficient balance")

        if self._empty:
            content = ""
        else:
            system = messages[0].content
            user = messages[-1].content
            if system == ROUTING_SYSTEM_PROMPT:
                content = self._route(user)
            elif system.startswith(GROUPED_SYSTEM_PROMPT):
                # El agrupado lleva, además, las instrucciones de la FICHA (misma llamada).
                assert FICHA_INSTRUCTIONS in system
                content = self._grouped(user)
            else:
                assert FICHA_INSTRUCTIONS in user
                content = self._per_module(system, user)
        return LLMResult(
            content=content,
            model="fake",
            usage=LLMUsage(
                prompt_tokens=10,
                completion_tokens=1,
                total_tokens=11,
                cache_hit_tokens=4,
                cache_miss_tokens=6,
            ),
            cost_usd=Decimal("0"),
            latency_ms=1,
            finish_reason="length" if self._truncated else "stop",
        )

    @staticmethod
    def _messages(user: str) -> list[dict[str, Any]]:
        parsed: list[dict[str, Any]] = json.loads(user.split(_MESSAGES_MARKER, 1)[1])
        return parsed

    def _route(self, user: str) -> str:
        catalog = user.split(_MESSAGES_MARKER, 1)[0]
        offered = [
            line[2 : line.index(":")] for line in catalog.splitlines() if line.startswith("- ")
        ]
        chosen = (
            offered
            if self._route_choose is None
            else [s for s in offered if s in self._route_choose]
        )
        return json.dumps({"modules": chosen})

    def _grouped(self, user: str) -> str:
        head, _, tail = user.partition(_MESSAGES_MARKER)
        slugs = [
            line[len("### Módulo: ") :].strip()
            for line in head.splitlines()
            if line.startswith("### Módulo: ")
        ]
        msgs: list[dict[str, Any]] = json.loads(tail)
        out: dict[str, Any] = {slug: [_item(slug, m, self._bogus) for m in msgs] for slug in slugs}
        out["fichas"] = _fichas(msgs)
        return json.dumps(out)

    def _per_module(self, system: str, user: str) -> str:
        slug = _PROMPT_TO_SLUG.get(system, "finance")
        msgs = self._messages(user)
        return json.dumps(
            {"items": [_item(slug, m, self._bogus) for m in msgs], "fichas": _fichas(msgs)}
        )


def _fichas(msgs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Una ficha por mensaje del lote, como la pide `FICHA_INSTRUCTIONS`."""
    return [
        {
            "ids": m.get("ids", [m["id"]]),
            "asunto": f"Asunto del mensaje {m['id']}",
            "organizacion": "Org",
            "tipo": "aviso",
            "claves": ["prueba", str(m["id"])],
        }
        for m in msgs
    ]


# ----- helpers ------------------------------------------------------------------- #


def _seed(source_id: int, ext: str, tier: str, payload: dict[str, Any], minute: int = 0) -> int:
    with connection() as c:
        iid = c.execute(
            text(
                """
                INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload)
                VALUES (1, :sid, :eid, :occ, CAST(:p AS JSONB)) RETURNING id
                """
            ),
            {
                "sid": source_id,
                "eid": ext,
                "occ": datetime(2026, 5, 28, 12, minute, tzinfo=UTC),
                "p": json.dumps(payload),
            },
        ).scalar()
        c.execute(
            text("INSERT INTO classifications (user_id, inbox_id, tier) VALUES (1, :iid, :tier)"),
            {"iid": iid, "tier": tier},
        )
    assert iid is not None
    return int(iid)


def _new_source(name: str, source_type: str) -> int:
    with connection() as c:
        sid = c.execute(
            text("INSERT INTO sources (user_id, name, type) VALUES (1, :n, :t) RETURNING id"),
            {"n": name, "t": source_type},
        ).scalar()
    assert sid is not None
    return int(sid)


def _enable(slug: str = "finance") -> None:
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO module_settings (user_id, module_slug, enabled) "
                "VALUES (1, :slug, TRUE) "
                "ON CONFLICT (user_id, module_slug) DO UPDATE SET enabled = TRUE"
            ),
            {"slug": slug},
        )


def _count(table: str) -> int:
    with connection() as c:
        return int(c.execute(text(f"SELECT count(*) FROM {table}")).scalar() or 0)


def _count_purpose(purpose: str) -> int:
    with connection() as c:
        return int(
            c.execute(
                text("SELECT count(*) FROM llm_calls WHERE purpose = :p"), {"p": purpose}
            ).scalar()
            or 0
        )


# ----- camino feliz + short-circuit ---------------------------------------------- #


def test_extracts_expenses_from_batch_window(seed_source: dict[str, Any]) -> None:
    sid = seed_source["id"]  # type 'imap' → EMAIL
    _enable()
    _seed(sid, "m1", "batch", {"subject": "luz", "body_text": "pagué $4500"}, minute=0)
    _seed(sid, "m2", "batch", {"subject": "agua", "body_text": "pagué $1200"}, minute=1)

    fake = FakeExtractLLM()
    stats = asyncio.run(run_extraction(1, client=fake))

    assert fake.calls == 1  # una ventana batch → una llamada de extracción
    assert stats.items == 2  # un gasto por mensaje
    assert _count("mod_finance_transactions") == 2
    assert _count("module_extractions") == 2


def test_short_circuit_no_routing_llm(seed_source: dict[str, Any]) -> None:
    _enable()
    _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"})

    asyncio.run(run_extraction(1, client=FakeExtractLLM()))

    assert _count_purpose("module_route") == 0  # un solo módulo → no se gasta LLM en rutear
    assert _count_purpose("extract_finance") == 1


def test_individual_one_call_each(seed_source: dict[str, Any]) -> None:
    sid = seed_source["id"]
    _enable()
    _seed(sid, "i1", "individual", {"body_text": "pagué $4500"})
    _seed(sid, "i2", "individual", {"body_text": "pagué $1200"})

    fake = FakeExtractLLM()
    stats = asyncio.run(run_extraction(1, client=fake))

    assert fake.calls == 2
    assert stats.items == 2


# ----- idempotencia -------------------------------------------------------------- #


def test_idempotent(seed_source: dict[str, Any]) -> None:
    _enable()
    _seed(seed_source["id"], "m1", "individual", {"body_text": "pagué $4500"})

    asyncio.run(run_extraction(1, client=FakeExtractLLM()))
    second = asyncio.run(run_extraction(1, client=FakeExtractLLM()))

    assert second.items == 0
    assert _count("mod_finance_transactions") == 1


# ----- atribución alucinada ------------------------------------------------------ #


def test_attribution_miss_discarded(seed_source: dict[str, Any]) -> None:
    _enable()
    _seed(seed_source["id"], "m1", "individual", {"body_text": "pagué $4500"})

    stats = asyncio.run(run_extraction(1, client=FakeExtractLLM(bogus_id=999999)))

    assert stats.items == 0
    assert stats.discarded == 1
    assert _count("mod_finance_transactions") == 0
    # el mensaje igual quedó marcado (considerado) → no se reprocesa en loop
    assert _count("module_extractions") == 1


# ----- pre-filtro consumes_kinds ------------------------------------------------- #


def test_social_source_excluded(seed_source: dict[str, Any]) -> None:
    """finance no consume SOCIAL → un post de instagram no entra al work-set."""
    ig = _new_source("ig", "instagram")
    _enable()
    _seed(ig, "p1", "batch", {"text": "mirá esta promo $999"})

    fake = FakeExtractLLM()
    stats = asyncio.run(run_extraction(1, client=fake))

    assert fake.calls == 0
    assert stats.items == 0
    assert _count("mod_finance_transactions") == 0


def test_chat_window_weaves_chat_structure() -> None:
    """Un lote de chat → el orquestador teje (paso 5, ANTES del ruteo) canal + identidad del
    remitente + participa_en, INDEPENDIENTE de la extracción LLM (el hook de `_process_window`).
    identidades activa: es quien crea la identidad del remitente."""
    from memex.relations.edges import RELTYPE_PARTICIPA_EN, list_edges

    tg = _new_source("tg", "telegram")
    with connection() as c:  # grupo cercano: todo remitente gana ficha
        c.execute(
            text(
                'UPDATE sources SET config = \'{"allowed_chats": [{"chat_id": -100777, '
                '"mode": "intimo"}]}\' WHERE id = :id'
            ),
            {"id": tg},
        )
    payload = {
        "chat_id": "-100777",
        "chat_kind": "group",
        "chat_title": "Parche",
        "sender": {
            "user_id": "424242",
            "username": "juani",
            "display_name": "Juani",
            "is_bot": False,
        },
        "message_id": 1,
        "text": "hola",
        "date": "2026-05-28T12:00:00Z",
    }
    _seed(tg, "c1", "batch", payload)
    _enable("identidades")

    asyncio.run(run_extraction(1, client=FakeExtractLLM(empty=True)))

    assert _count("mod_canales") == 1
    with connection() as c:
        idf = c.execute(
            text(
                "SELECT count(*) FROM mod_identidades_identifiers WHERE user_id = 1 "
                "AND platform = 'telegram' AND kind = 'platform_id' AND value_norm = '424242'"
            )
        ).scalar()
        edges = list_edges(c, 1, producer="canal")
    assert idf == 1  # remitente creado con su platform_id (estructura de chat tejida)
    assert len(edges) == 1
    assert edges[0].relation_type == RELTYPE_PARTICIPA_EN
    assert edges[0].src.slug == "identidades:person"  # dirigida: quién → dónde
    assert edges[0].dst.slug == "canal"


# ----- módulo deshabilitado ------------------------------------------------------ #


def test_disabled_module_no_work(seed_source: dict[str, Any]) -> None:
    _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"})  # finance NO habilitado

    fake = FakeExtractLLM()
    stats = asyncio.run(run_extraction(1, client=fake))

    assert fake.calls == 0
    assert stats.items == 0


def test_blacklist_not_extracted(seed_source: dict[str, Any]) -> None:
    _enable()
    _seed(seed_source["id"], "m1", "blacklist", {"body_text": "promo"})

    fake = FakeExtractLLM()
    stats = asyncio.run(run_extraction(1, client=fake))

    assert fake.calls == 0
    assert stats.items == 0


# ----- best-effort --------------------------------------------------------------- #


def test_error_mid_run_is_best_effort(seed_source: dict[str, Any]) -> None:
    sid = seed_source["id"]
    _enable()
    _seed(sid, "i1", "individual", {"body_text": "pagué $4500"})
    _seed(sid, "i2", "individual", {"body_text": "pagué $1200"})

    fake = FakeExtractLLM(fail_on_call=2)  # la 2da ventana explota
    stats = asyncio.run(run_extraction(1, client=fake))

    assert stats.items == 1
    assert stats.errors == 1
    assert _count("mod_finance_transactions") == 1
    # la ventana que falló sigue pendiente → otra corrida la procesa, sin duplicar la 1ra
    second = asyncio.run(run_extraction(1, client=FakeExtractLLM()))
    assert second.items == 1
    assert _count("mod_finance_transactions") == 2


def test_quota_error_aborts_run(seed_source: dict[str, Any]) -> None:
    """402/saldo agotado NO es best-effort: aborta la corrida (se propaga) y las ventanas
    restantes no se procesan. Lo ya persistido queda (no hay rollback global)."""
    sid = seed_source["id"]
    _enable()
    _seed(sid, "i1", "individual", {"body_text": "pagué $4500"}, minute=0)
    _seed(sid, "i2", "individual", {"body_text": "pagué $1200"}, minute=1)

    fake = FakeExtractLLM(quota_on_call=2)  # la 1ra ventana extrae; la 2da se queda sin saldo
    with pytest.raises(LLMQuotaError):
        asyncio.run(run_extraction(1, client=fake))

    assert fake.calls == 2  # abortó en la 2da, no siguió de largo
    assert _count("mod_finance_transactions") == 1  # la 1ra ventana sí persistió


# ----- dead-letter (gap c): veneno → 'pendiente de revisión' tras N fallos ------------- #


def test_poison_window_dead_lettered_after_max_attempts(seed_source: dict[str, Any]) -> None:
    """Una ventana que falla SIEMPRE: tras MAX_WORK_ATTEMPTS fallos el mensaje pasa a 'review' y el
    workset lo excluye. `requeue` lo devuelve y con un fake sano se extrae."""
    _enable()
    iid = _seed(seed_source["id"], "i1", "individual", {"body_text": "pagué $4500"})

    for _ in range(MAX_WORK_ATTEMPTS):  # cada corrida: 1 ventana, falla en la 1ra llamada
        stats = asyncio.run(run_extraction(1, client=FakeExtractLLM(fail_on_call=1)))
        assert stats.errors == 1

    # en 'review' → excluido del workset → no hay más trabajo
    after = asyncio.run(run_extraction(1, client=FakeExtractLLM(fail_on_call=1)))
    assert after.windows == 0
    assert iid in [it["inbox_id"] for it in list_review(1, STAGE_EXTRACT)]

    # requeue → vuelve al workset; con un fake sano se extrae
    assert requeue(1, STAGE_EXTRACT, iid) is True
    recovered = asyncio.run(run_extraction(1, client=FakeExtractLLM()))
    assert recovered.items == 1
    assert _count("mod_finance_transactions") == 1


def test_quota_abort_does_not_dead_letter(seed_source: dict[str, Any]) -> None:
    """El 402/saldo aborta la corrida pero NO cuenta como fallo de dead-letter: el mensaje no se
    manda a revisión (un saldo recargado debe poder reintentarlo)."""
    _enable()
    _seed(seed_source["id"], "i1", "individual", {"body_text": "pagué $4500"})

    with pytest.raises(LLMQuotaError):
        asyncio.run(run_extraction(1, client=FakeExtractLLM(quota_on_call=1)))

    assert list_review(1, STAGE_EXTRACT) == []


def test_defer_error_leaves_unit_pending_and_the_run_goes_on(
    seed_source: dict[str, Any],
) -> None:
    """Sin cuota del proveedor de suscripción (`LLMDeferError`): la unidad queda SIN cursor (se
    reintenta sola), no es error ni falla del mensaje, la corrida no aborta y las otras ventanas
    siguen. Con cuota de vuelta, la siguiente corrida la termina."""
    from memex.llm import LLMDeferError

    sid = seed_source["id"]
    _enable()
    a = _seed(sid, "d1", "individual", {"body_text": "pagué $4500"})
    b = _seed(sid, "d2", "individual", {"body_text": "pagué $1200"})

    class DeferOnce(FakeExtractLLM):
        async def complete(self, messages: Sequence[ChatMessage], **kw: Any) -> LLMResult:
            self.calls += 1
            if self.calls == 1:
                raise LLMDeferError(0, "codex sin cuota", retry_after_s=3600.0)
            return await super().complete(messages, **kw)

    stats = asyncio.run(run_extraction(1, client=DeferOnce()))
    assert stats.errors == 0 and stats.items == 1
    assert stats.deferred == {a} or stats.deferred == {b}
    pendiente = next(iter(stats.deferred))
    assert list_review(1, STAGE_EXTRACT) == []
    with connection() as c:
        assert (
            c.execute(
                text("SELECT count(*) FROM work_item_failures WHERE inbox_id = :i"),
                {"i": pendiente},
            ).scalar_one()
            == 0
        )
        assert (
            c.execute(
                text("SELECT count(*) FROM module_extractions WHERE inbox_id = :i"),
                {"i": pendiente},
            ).scalar_one()
            == 0
        )
    # Volvió la cuota: solo lo pendiente se extrae.
    stats2 = asyncio.run(run_extraction(1, client=FakeExtractLLM()))
    assert stats2.items == 1 and stats2.deferred == set()
    assert _count("mod_finance_transactions") == 2


# ----- Etapa A: split de ruteo en chunks ----------------------------------------- #


def test_route_chunking_one_call_per_chunk(seed_source: dict[str, Any]) -> None:
    """Con route_chunk_size=1 y 2 candidatos → una llamada de ruteo por chunk (2), unión = ambos."""
    sid = seed_source["id"]
    _enable("finance")
    _enable("calendar")
    _seed(sid, "m1", "batch", {"body_text": "pagué $4500"}, minute=0)
    _seed(sid, "m2", "batch", {"body_text": "pagué $1200"}, minute=1)

    fake = FakeExtractLLM()
    stats = asyncio.run(run_extraction(1, route_chunk_size=1, client=fake))

    assert _count_purpose("module_route") == 2  # un chunk por módulo
    assert stats.items == 4  # finance 2 + calendar 2 (chunking del ruteo, no de la extracción)
    assert _count("mod_finance_transactions") == 2
    assert _count("mod_calendar_events") == 2


def test_no_chunking_single_route_call(seed_source: dict[str, Any]) -> None:
    """Default (sin chunk) con 2 candidatos → una sola llamada de ruteo."""
    _enable("finance")
    _enable("calendar")
    _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"})

    asyncio.run(run_extraction(1, client=FakeExtractLLM()))

    assert _count_purpose("module_route") == 1


def test_routing_disabled_skips_route_and_runs_all(seed_source: dict[str, Any]) -> None:
    """Perilla OFF → 0 llamadas de ruteo; un módulo que el router PODARÍA igual se extrae."""
    sid = seed_source["id"]
    _enable("finance")
    _enable("calendar")
    _seed(sid, "m1", "batch", {"body_text": "pagué $4500"})

    # route_choose=["finance"]: si el ruteo corriera, calendar quedaría podado. Con la perilla OFF
    # no hay ruteo → calendar se extrae igual (se mandan TODOS los candidatos juntos).
    fake = FakeExtractLLM(route_choose=["finance"])
    asyncio.run(run_extraction(1, routing_enabled=False, client=fake))

    assert _count_purpose("module_route") == 0  # sin gasto de LLM en rutear
    assert _count("mod_finance_transactions") == 1
    assert _count("mod_calendar_events") == 1  # NO podado pese a route_choose=["finance"]


# ----- Etapa B: extracción agrupada (grouped / all) ------------------------------ #


def test_grouped_single_extraction_call(seed_source: dict[str, Any]) -> None:
    """grouped: finance+calendar en UNA llamada (`extract_grouped`), persistencia y cursor por
    módulo en su propia tx."""
    sid = seed_source["id"]
    _enable("finance")
    _enable("calendar")
    _seed(sid, "m1", "batch", {"body_text": "pagué $4500"}, minute=0)
    _seed(sid, "m2", "batch", {"body_text": "pagué $1200"}, minute=1)

    stats = asyncio.run(
        run_extraction(1, batching_policy="grouped", group_size=2, client=FakeExtractLLM())
    )

    assert _count_purpose("extract_grouped") == 1
    assert _count_purpose("extract_finance") == 0
    assert _count_purpose("extract_calendar") == 0
    assert _count("mod_finance_transactions") == 2
    assert _count("mod_calendar_events") == 2
    assert _count("module_extractions") == 4  # 2 mensajes x 2 módulos
    assert set(stats.by_module) == {"finance", "calendar"}


def test_fichas_saved_once_per_message_embedded_and_forgotten_on_force(
    seed_source: dict[str, Any],
) -> None:
    """La ficha viene en la MISMA respuesta de extracción: se guarda una por mensaje, se embebe
    con el modelo de fichas (slug `inbox`) y `force` la suelta junto con lo extraído."""
    sid = seed_source["id"]
    _enable("finance")
    _enable("calendar")
    a = _seed(sid, "f1", "batch", {"body_text": "pagué $4500"}, minute=0)
    b = _seed(sid, "f2", "batch", {"body_text": "pagué $1200"}, minute=1)
    emb = FixedEmbedder()
    with use_embedder(emb):
        stats = asyncio.run(
            run_extraction(1, batching_policy="grouped", group_size=2, client=FakeExtractLLM())
        )
        assert stats.fichas == 2 and emb.calls == 1
        with connection() as c:
            fichas = read_fichas(c, 1, [a, b])
            assert fichas[a].asunto == f"Asunto del mensaje {a}" and fichas[a].tipo == "aviso"
            assert fichas[b].claves == ("prueba", str(b))
            n_vec = c.execute(
                text("SELECT count(*) FROM semantic_vectors WHERE slug = :s"), {"s": SLUG_INBOX}
            ).scalar_one()
            assert n_vec == 2
        # Idempotente: nada pendiente → ni llamada ni ficha nueva.
        stats2 = asyncio.run(run_extraction(1, client=FakeExtractLLM()))
        assert stats2.fichas == 0
        # `force` olvida ficha + vector y los vuelve a escribir.
        stats3 = asyncio.run(run_extraction(1, inbox_ids=[a], force=True, client=FakeExtractLLM()))
        assert stats3.fichas == 1
        with connection() as c:
            assert set(read_fichas(c, 1, [a, b])) == {a, b}
            n_vec = c.execute(
                text("SELECT count(*) FROM semantic_vectors WHERE slug = :s"), {"s": SLUG_INBOX}
            ).scalar_one()
            assert n_vec == 2


def test_default_policy_groups_one_call(seed_source: dict[str, Any]) -> None:
    """DEFAULT (sin pasar batching_policy) = grouped: un correo individual con 2 módulos elegidos se
    extrae en UNA sola llamada `extract_grouped`, NO una por módulo. Lockea la invariante (el
    benchmark muestra que separar por módulo reenvía el correo N veces → más caro)."""
    sid = seed_source["id"]
    _enable("finance")
    _enable("calendar")
    _seed(sid, "i1", "individual", {"body_text": "pagué $4500"})

    asyncio.run(run_extraction(1, client=FakeExtractLLM()))

    assert _count_purpose("extract_grouped") == 1
    assert _count_purpose("extract_finance") == 0
    assert _count_purpose("extract_calendar") == 0


def test_per_module_opt_in_splits_calls(seed_source: dict[str, Any]) -> None:
    """`per_module` NO se quitó: como opción explícita parte en una llamada por módulo
    (`extract_<slug>`), sin `extract_grouped`."""
    sid = seed_source["id"]
    _enable("finance")
    _enable("calendar")
    _seed(sid, "i1", "individual", {"body_text": "pagué $4500"})

    asyncio.run(run_extraction(1, batching_policy="per_module", client=FakeExtractLLM()))

    assert _count_purpose("extract_finance") == 1
    assert _count_purpose("extract_calendar") == 1
    assert _count_purpose("extract_grouped") == 0
    # El registro de costo del path OK per-módulo conserva el desglose de caché del usage real.
    with connection() as c:
        hits = c.execute(
            text(
                "SELECT DISTINCT cache_hit_tokens FROM llm_calls "
                "WHERE purpose LIKE 'extract_%' AND status = 'ok'"
            )
        ).scalar_one()
    assert hits == 4


def test_all_policy_single_group(seed_source: dict[str, Any]) -> None:
    _enable("finance")
    _enable("calendar")
    _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"})

    asyncio.run(run_extraction(1, batching_policy="all", client=FakeExtractLLM()))

    assert _count_purpose("extract_grouped") == 1
    assert _count("mod_finance_transactions") == 1
    assert _count("mod_calendar_events") == 1


def test_grouped_idempotent(seed_source: dict[str, Any]) -> None:
    _enable("finance")
    _enable("calendar")
    _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"})

    asyncio.run(run_extraction(1, batching_policy="grouped", group_size=2, client=FakeExtractLLM()))
    second = asyncio.run(
        run_extraction(1, batching_policy="grouped", group_size=2, client=FakeExtractLLM())
    )

    assert second.items == 0
    assert _count("mod_finance_transactions") == 1
    assert _count("mod_calendar_events") == 1


def test_grouped_empty_content_retryable(seed_source: dict[str, Any]) -> None:
    """Content vacío en la llamada agrupada → error, sin cursor (reintentable)."""
    _enable("finance")
    _enable("calendar")
    _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"})

    stats = asyncio.run(
        run_extraction(
            1, batching_policy="grouped", group_size=2, client=FakeExtractLLM(empty=True)
        )
    )

    assert stats.errors == 1
    assert _count("mod_finance_transactions") == 0
    assert _count("module_extractions") == 0  # sin cursor → reintentable


# ----- truncado (finish_reason != stop) → reintentable, sin pérdida silenciosa --------- #


def test_truncated_extract_retryable(seed_source: dict[str, Any]) -> None:
    """Respuesta truncada (finish_reason='length') → error, NO se cursorea (reintentable). El bug
    era: parse_items da [] sobre el JSON cortado y se cursoreaba '0 items' (pérdida silenciosa)."""
    _enable()
    _seed(seed_source["id"], "m1", "individual", {"body_text": "pagué $4500"})

    stats = asyncio.run(run_extraction(1, client=FakeExtractLLM(truncated=True)))

    assert stats.errors == 1
    assert stats.items == 0
    assert _count("mod_finance_transactions") == 0
    assert _count("module_extractions") == 0  # sin cursor → reintentable

    # Segunda corrida con respuesta completa → se extrae (prueba que NO se perdió el mensaje).
    second = asyncio.run(run_extraction(1, client=FakeExtractLLM()))
    assert second.items == 1
    assert _count("mod_finance_transactions") == 1


def test_truncated_grouped_retryable(seed_source: dict[str, Any]) -> None:
    """Truncado en la llamada agrupada → ningún módulo del grupo se cursorea (reintentable)."""
    _enable("finance")
    _enable("calendar")
    _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"})

    stats = asyncio.run(
        run_extraction(
            1, batching_policy="grouped", group_size=2, client=FakeExtractLLM(truncated=True)
        )
    )

    assert stats.errors == 1
    assert _count("mod_finance_transactions") == 0
    assert _count("mod_calendar_events") == 0
    assert _count("module_extractions") == 0  # sin cursor → reintentable


# ----- seam de identidad a través del orquestador (optional_deps + FASE 2 topo) -------- #


def _seeded_identity(name: str) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO mod_identidades (user_id, kind, display_name) "
                    "VALUES (1, 'organizacion', :n) RETURNING id"
                ),
                {"n": name},
            ).scalar_one()
        )


def _finance_fk() -> int | None:
    with connection() as c:
        val = c.execute(
            text("SELECT counterparty_identity_id FROM mod_finance_transactions WHERE user_id = 1")
        ).scalar_one()
    return int(val) if val is not None else None


def test_orchestrator_resolves_counterparty_identity(seed_source: dict[str, Any]) -> None:
    """End-to-end: con identidades ACTIVO, finanzas recibe su handle (`ctx.deps`, vía
    `optional_deps`) en FASE 2 y persiste el FK de la contraparte. `route_choose=['finance']`: no se
    extrae en esta ventana pero igual provee el dominio (handle ligado a active_by_slug)."""
    _enable("finance")
    _enable("identidades")
    oid = _seeded_identity("Test")  # el fake emite counterparty="Test"
    _seed(seed_source["id"], "m1", "individual", {"body_text": "pagué $4500"})

    asyncio.run(run_extraction(1, client=FakeExtractLLM(route_choose=["finance"])))

    assert _finance_fk() == oid


def test_orchestrator_finance_runs_without_identidades(seed_source: dict[str, Any]) -> None:
    """Dependencia BLANDA: identidades APAGADO → finanzas corre igual (no se dropea) y el FK queda
    NULL aunque la identidad exista (sin handle no se resuelve; el dedup cae al texto)."""
    _enable("finance")  # identidades NO habilitado
    _seeded_identity("Test")
    _seed(seed_source["id"], "m1", "individual", {"body_text": "pagué $4500"})

    stats = asyncio.run(run_extraction(1, client=FakeExtractLLM()))

    assert stats.items == 1
    assert _finance_fk() is None


def test_routed_out_cursor_cuenta_atribucion_previa(seed_source: dict[str, Any]) -> None:
    """Cursor ruteado-fuera: si el dominio YA atribuye hechos al mensaje (p. ej. de una corrida
    previa cuyo ruteo eligió distinto), `item_count` los conserva en vez de degradarlos a 0 —
    la señal de relevancia no depende de qué módulos rutee ESTA corrida."""
    _enable("finance")
    _enable("calendar")
    iid = _seed(seed_source["id"], "m1", "individual", {"body_text": "reunión mañana"})
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO mod_finance_transactions "
                "(user_id, source_inbox_ids, direction, amount, currency, occurred_at, "
                " occurred_at_precision, counterparty) "
                "VALUES (1, CAST(:ids AS BIGINT[]), 'egreso', 10, 'USD', :at, 'datetime', 'Onda')"
            ),
            {"ids": [iid], "at": datetime(2026, 5, 28, 11, 0, tzinfo=UTC)},
        )

    asyncio.run(run_extraction(1, client=FakeExtractLLM(route_choose=["calendar"])))

    with connection() as c:
        cnt = c.execute(
            text(
                "SELECT item_count FROM module_extractions "
                "WHERE inbox_id = :i AND module_slug = 'finance'"
            ),
            {"i": iid},
        ).scalar()
    assert cnt == 1


def test_read_extractions_de_hardcoded_returns_all_module_keys() -> None:
    """read_extractions itera el registry (de-hardcodeado): TODAS las claves de módulo presentes
    —incluida identidades, que antes no aparecía— aun sin datos, para no soltar una clave que el
    front lee. `done=False` cuando ningún módulo corrió sobre el mensaje."""
    from memex.modules import known_modules
    from memex.modules.orchestrator import read_extractions

    ext = read_extractions(1, 999_999)

    assert ext["done"] is False
    assert ext["modules"] == []
    for slug in known_modules():
        assert ext[slug] == [], f"la clave {slug} debe existir y venir vacía"
    assert {"finance", "calendar", "hackathones", "identidades"} <= set(ext)


# ----- traza jerárquica (trace_nodes) -------------------------------------------- #


def test_extract_inbox_writes_trace_tree(seed_source: dict[str, Any]) -> None:
    """extract_inbox (un mensaje) materializa el árbol: root + span de módulo + entidad por
    transacción (lo emite finance.dedup vía ctx.trace)."""
    from memex.modules.orchestrator import extract_inbox

    _enable("finance")
    iid = _seed(seed_source["id"], "m1", "individual", {"body_text": "pagué $4500"})
    asyncio.run(extract_inbox(1, iid, client=FakeExtractLLM()))

    with connection() as c:
        rows = (
            c.execute(
                text(
                    "SELECT kind, module_slug, ref_table FROM trace_nodes "
                    "WHERE inbox_id = :i ORDER BY id"
                ),
                {"i": iid},
            )
            .mappings()
            .all()
        )
    assert any(r["kind"] == "root" for r in rows)
    assert any(r["kind"] == "module" and r["module_slug"] == "finance" for r in rows)
    assert any(r["kind"] == "entity" and r["ref_table"] == "mod_finance_transactions" for r in rows)


def test_run_extraction_batch_writes_trace_per_message(seed_source: dict[str, Any]) -> None:
    """run_extraction (lote) ahora materializa un árbol POR mensaje: un root por inbox + la entidad
    de cada transacción colgando del root de SU mensaje (atribución por `source_inbox_ids`), no del
    primero del lote. El costo compartido se reparte cost/N al leer (ver test_core_trace)."""
    _enable("finance")
    m1 = _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"}, minute=0)
    m2 = _seed(seed_source["id"], "m2", "batch", {"body_text": "pagué $9000"}, minute=1)
    asyncio.run(run_extraction(1, client=FakeExtractLLM()))

    with connection() as c:
        roots = {
            int(r["inbox_id"])
            for r in c.execute(
                text("SELECT inbox_id FROM trace_nodes WHERE kind = 'root'")
            ).mappings()
        }
        # entity → span de módulo → root; join a la transacción para ver su atribución real.
        attribution = (
            c.execute(
                text(
                    """
                    SELECT root.inbox_id AS root_inbox, tx.source_inbox_ids AS tx_inboxes
                    FROM trace_nodes e
                    JOIN trace_nodes mod ON mod.id = e.parent_id
                    JOIN trace_nodes root ON root.id = mod.parent_id
                    JOIN mod_finance_transactions tx ON tx.id = e.ref_id
                    WHERE e.kind = 'entity' AND e.ref_table = 'mod_finance_transactions'
                    """
                )
            )
            .mappings()
            .all()
        )
    assert roots == {m1, m2}  # un root por mensaje del lote (antes: 0 — batch no tenía árbol)
    assert len(attribution) == 2  # una entidad por mensaje
    for r in attribution:  # cada transacción colgó del root de SU mensaje, no del primero del lote
        assert r["root_inbox"] in r["tx_inboxes"]


# ----- segunda verificación (CAP_VERIFY) en la fase de extracción ------------------- #


class FakeVerifyLLM(FakeExtractLLM):
    """Como `FakeExtractLLM`, pero el extractor de calendar emite una fecha a un año atrás
    (plantilla reciclada) y el juez de `calendar_date_verify` la corrige."""

    def __init__(self) -> None:
        super().__init__()
        self.verify_calls = 0

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str | None = None,
        response_format: ResponseFormat = "text",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult:
        from memex.modules.calendar.verify import VERIFY_SYSTEM_PROMPT

        system = messages[0].content
        if system == VERIFY_SYSTEM_PROMPT:
            self.verify_calls += 1
            assert "enviado: 2026-05-28" in messages[-1].content
            content = json.dumps(
                {
                    "verdict": "fix",
                    "starts_on": "2026-06-05",
                    "ends_on": None,
                    "confidence": 0.9,
                    "rationale": "plantilla reciclada",
                }
            )
        elif system == CalendarModule.extraction_prompt:
            msgs = self._messages(messages[-1].content)
            content = json.dumps(
                {
                    "items": [
                        {
                            "source_inbox_ids": [m["id"]],
                            "title": "Demo Fest 2610",
                            "starts_on": "2025-06-05",
                            "evidence": m["text"],
                        }
                        for m in msgs
                    ]
                }
            )
        else:
            return await super().complete(
                messages,
                model=model,
                response_format=response_format,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        return LLMResult(
            content=content,
            model="fake",
            usage=LLMUsage(prompt_tokens=10, completion_tokens=1, total_tokens=11),
            cost_usd=Decimal("0.001"),
            latency_ms=1,
        )


def test_verify_hook_fixes_far_date_and_records_cost(seed_source: dict[str, Any]) -> None:
    """Un evento a un año de la recepción pasa por el juez en FASE 1: se persiste corregido, la
    llamada queda en `llm_calls` con `purpose='calendar_date_verify'` y cuelga de la traza."""
    sid = seed_source["id"]
    _enable("calendar")
    iid = _seed(sid, "m1", "batch", {"body_text": "Fecha: Viernes, 5 de junio de 2025"})

    fake = FakeVerifyLLM()
    stats = asyncio.run(run_extraction(1, client=fake))

    assert fake.verify_calls == 1
    assert stats.items == 1
    with connection() as c:
        stored = c.execute(text("SELECT starts_on FROM mod_calendar_events")).scalar_one()
        purpose_rows = c.execute(
            text("SELECT inbox_id, metadata->>'applied' FROM llm_calls WHERE purpose = :p"),
            {"p": "calendar_date_verify"},
        ).all()
    assert str(stored) == "2026-06-05"
    assert [(int(r[0]), r[1]) for r in purpose_rows] == [(iid, "fix")]


def test_finance_skips_group_chats_unless_intimate() -> None:
    """Finanzas no lee chats de grupo (anuncios/programa): «recibirán 5 XLM» no es un movimiento
    del usuario. En un grupo íntimo sí."""
    tg = _new_source("tg-fin", "telegram")
    payload = {
        "chat_id": "-100999",
        "chat_kind": "supergroup",
        "chat_title": "Comunidad",
        "sender": {"user_id": "77", "display_name": "Orga", "is_bot": False},
        "message_id": 1,
        "text": "Quienes completen la actividad recibirán 5 XLM",
        "date": "2026-05-28T12:00:00Z",
    }
    _seed(tg, "f1", "batch", payload)
    _enable("finance")
    fake = FakeExtractLLM()
    asyncio.run(run_extraction(1, client=fake))
    assert fake.calls == 0  # sin naturaleza íntima, finanzas ni mira la ventana
    with connection() as c:
        c.execute(
            text('UPDATE sources SET config = \'{"chat_mode_default": "intimo"}\' WHERE id = :id'),
            {"id": tg},
        )
        c.execute(text("DELETE FROM module_extractions"))
    fake2 = FakeExtractLLM()
    asyncio.run(run_extraction(1, client=fake2))
    assert fake2.calls >= 1


# ----- corrida acotada a módulos (`modules=`, el `--module` del reproceso) -------- #


def _cursor_slugs(inbox_id: int) -> set[str]:
    with connection() as c:
        return {
            str(r[0])
            for r in c.execute(
                text("SELECT module_slug FROM module_extractions WHERE inbox_id = :i"),
                {"i": inbox_id},
            )
        }


def _ids(table: str) -> list[int]:
    with connection() as c:
        return [int(r[0]) for r in c.execute(text(f"SELECT id FROM {table} ORDER BY id"))]


def test_modules_acota_la_corrida_y_lo_demas_queda_pendiente(seed_source: dict[str, Any]) -> None:
    """Acotada a un módulo, la corrida extrae y marca solo ese; el otro sigue pendiente y lo hace
    la corrida normal después, sin repetir el primero."""
    _enable("finance")
    _enable("calendar")
    iid = _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"})

    asyncio.run(run_extraction(1, modules=["finance"], client=FakeExtractLLM()))
    assert _cursor_slugs(iid) == {"finance"}
    assert _count("mod_finance_transactions") == 1
    assert _count("mod_calendar_events") == 0

    asyncio.run(run_extraction(1, client=FakeExtractLLM()))
    assert _cursor_slugs(iid) == {"finance", "calendar"}
    assert _count("mod_finance_transactions") == 1
    assert _count("mod_calendar_events") == 1


def test_force_con_modules_olvida_y_relee_solo_esos(seed_source: dict[str, Any]) -> None:
    """Re-leer UN módulo no se lleva lo que sacaron los demás (2026-10-01: por re-leer finanzas
    de un contrato se olvidaron también sus tareas, y la corrida no terminó)."""
    _enable("finance")
    _enable("calendar")
    iid = _seed(seed_source["id"], "m1", "batch", {"body_text": "pagué $4500"})
    asyncio.run(run_extraction(1, client=FakeExtractLLM()))
    finance_antes, calendar_antes = _ids("mod_finance_transactions"), _ids("mod_calendar_events")

    asyncio.run(
        run_extraction(1, inbox_ids=[iid], force=True, modules=["finance"], client=FakeExtractLLM())
    )
    assert _cursor_slugs(iid) == {"finance", "calendar"}
    assert _ids("mod_calendar_events") == calendar_antes  # intacto: ni olvidado ni re-leído
    finance_ahora = _ids("mod_finance_transactions")
    assert len(finance_ahora) == 1 and finance_ahora != finance_antes  # fila nueva


def test_extract_inbox_con_modules(seed_source: dict[str, Any]) -> None:
    from memex.modules.orchestrator import extract_inbox

    _enable("finance")
    _enable("calendar")
    iid = _seed(seed_source["id"], "m1", "individual", {"body_text": "pagué $4500"})
    out = asyncio.run(extract_inbox(1, iid, modules=["calendar"], client=FakeExtractLLM()))
    assert out["by_module"] == {"calendar": 1}
    assert _cursor_slugs(iid) == {"calendar"}


def test_modulo_desconocido_es_un_error_no_una_corrida_vacia() -> None:
    with pytest.raises(ValueError, match="desconocido"):
        asyncio.run(run_extraction(1, modules=["no-existe"], client=FakeExtractLLM()))
