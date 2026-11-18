"""Gemelos de asuntos: el asignador NO abre un asunto que ya es una cosa del catálogo. Nombre o
alias igual redirige sin juez; entidades en común o parecido por significado proponen y el juez
(`asuntos_judge`) decide; sin juez solo valen los exactos. Lo que el lote le atribuía al «nuevo»
(evidencia, hito, estado) va al existente y el nombre propuesto queda como alias."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.llm import LLMResult, LLMUsage
from memex.llm.config import LLMConfigError
from memex.modules.asuntos import gemelos, store
from memex.modules.asuntos.assign import SYSTEM_PROMPT, run_assign
from memex.modules.asuntos.settings import AsuntosSettings
from memex.semantic.embedder import FixedEmbedder, use_embedder
from tests.asuntos._seed import FakeLLM, asunto, msg, source

# Fechas RELATIVAS: el cierre automático por fecha (`close_expired`) cierra un asunto de tipo evento
# cuyo último hito pasó hace más de la gracia; con una fecha fija el test caducaba solo (falló
# desde 2026-10-01).
_HOY = date.today()
_T0 = datetime.combine(_HOY, time(12, 0), tzinfo=UTC)
_HITO = _HOY.isoformat()

BECA = "Beca Viaje 2026 (Fundación)"
BECA_DESC = (
    "Beca de la fundación (viaje y alojamiento) para ir a HackLisboa 2026, 25-26 de octubre."
)
HACK = "HackLisboa 2026"
HACK_DESC = "Aplicación enviada para participar en HackLisboa 2026, 25 y 26 de octubre."
OTRO = "Curso de cerámica"
OTRO_DESC = "Curso de cerámica los sábados."


class _Juez:
    """Juez de mentira: `same` fijo, cuenta llamadas y guarda el último prompt."""

    def __init__(self, same: bool, confidence: float = 0.9) -> None:
        self.same = same
        self.confidence = confidence
        self.calls = 0
        self.prompts: list[str] = []

    async def complete(self, messages: Any, **_: Any) -> LLMResult:
        self.calls += 1
        self.prompts.append(messages[-1].content)
        return LLMResult(
            content=json.dumps({"same": self.same, "confidence": self.confidence, "reason": "x"}),
            model="fake-judge",
            usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
            cost_usd=Decimal("0"),
            latency_ms=1,
        )

    async def aclose(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _sin_juez_real(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    def _no(_uid: int) -> Any:
        raise LLMConfigError("sin proveedor en tests")

    monkeypatch.setattr(gemelos, "_judge_client", _no)
    yield


class _ByName(FixedEmbedder):
    """Embedder fijo que reconoce la ficha por el NOMBRE que lleva («Asunto: <nombre>…»): el
    molde de ficha agrega tipo, claves y descripción, que cambian de un test a otro."""

    def embed(self, texts: Any) -> list[list[float]]:
        self.calls += 1
        out: list[list[float]] = []
        for t in texts:
            low = t.lower()
            vec = next((v for k, v in self.vectors.items() if low.startswith(f"asunto: {k}")), None)
            if vec is None:
                # desconocido: un eje que ningún vector conocido usa (los tres primeros)
                vec = [0.0] * self.dim
                vec[3 + hash(low) % (self.dim - 3)] = 1.0
            out.append(list(vec))
        return out


def _vectors() -> FixedEmbedder:
    pad = [0.0] * 5
    return _ByName(
        {BECA: [1.0, 0.95, 0.0, *pad], HACK: [0.95, 1.0, 0.0, *pad], OTRO: [0.0, 0.0, 1.0, *pad]},
        dim=8,
    )


def test_tokens_casi_iguales_y_distancia_de_una_letra() -> None:
    assert gemelos._edit_distance_le1("rizo", "riuzo")  # una letra de más, adentro
    assert gemelos._edit_distance_le1("cometa", "comeda")  # un cambio adentro
    assert gemelos._edit_distance_le1("marmol", "mamol")  # una letra de menos, adentro
    assert not gemelos._edit_distance_le1("rizo", "rizo")  # iguales no son «casi»
    assert not gemelos._edit_distance_le1("rizo", "riuzos")  # dos letras
    assert not gemelos._edit_distance_le1("curso", "cursos2")
    # al FINAL de la palabra es gramática, no otro nombre
    assert not gemelos._edit_distance_le1("proyecto", "proyectos")
    assert not gemelos._edit_distance_le1("paga", "pago")
    assert not gemelos._edit_distance_le1("avanza", "avanz")
    a, b = gemelos._tokens("Proyecto Riuzo"), gemelos._tokens("Proyecto Rizo")
    assert gemelos.near_tokens(a, b) == [("riuzo", "rizo")]
    # tokens cortos o números no cuentan; iguales tampoco; plurales tampoco
    assert gemelos.near_tokens(gemelos._tokens("Ciclo 2026"), gemelos._tokens("Ciclo 2025")) == []
    assert gemelos.near_tokens(gemelos._tokens("Beca Lisboa"), gemelos._tokens("Beca Lisboa")) == []
    assert (
        gemelos.near_tokens(gemelos._tokens("Citas médicas"), gemelos._tokens("Cita médica")) == []
    )


def _resp(m: int, *, name: str = HACK, description: str = HACK_DESC, ents: list[str]) -> str:
    return json.dumps(
        {
            "asignaciones": [
                {
                    "inbox_id": m,
                    "asunto": "nuevo:1",
                    "confianza": 0.95,
                    "hito": {"fecha": _HITO, "que": "Aplicación enviada"},
                }
            ],
            "nuevos": [
                {
                    "ref": "nuevo:1",
                    "nombre": name,
                    "tipo": "hackathon",
                    "descripcion": description,
                    "entidades": ents,
                    "semilla": "registro",
                }
            ],
            "actualizaciones": [
                {"asunto": "nuevo:1", "estado": "aplicación enviada", "cerrado": False}
            ],
            "relaciones": [],
        }
    )


def _set(aid: int, *, description: str, entities: list[str], aliases: tuple[str, ...] = ()) -> None:
    with connection() as c:
        c.execute(
            text(
                "UPDATE mod_asuntos SET description = :d, entities = :e, aliases = :al "
                "WHERE id = :a"
            ),
            {"d": description, "e": entities, "al": list(aliases), "a": aid},
        )


def _names() -> list[str]:
    with connection() as c:
        return [a.name for a in store.list_asuntos(c, 1)]


def test_prompt_dice_una_cosa_del_mundo_un_asunto() -> None:
    assert "UNA COSA DEL MUNDO, UN ASUNTO" in SYSTEM_PROMPT
    assert "NUNCA abre uno nuevo" in SYSTEM_PROMPT


@pytest.mark.asyncio
async def test_nombre_o_alias_igual_redirige_sin_juez() -> None:
    src = source()
    beca = asunto(BECA, kind="evento")
    _set(beca, description=BECA_DESC, entities=["Fundación"], aliases=(HACK,))
    m = msg(src, subject="You're on the list", from_addr="team@hack.org", occurred=_T0)
    llm = FakeLLM(_resp(m, ents=["Hack Lisboa"]))
    res = await run_assign(1, [m], client=llm, settings=AsuntosSettings())
    assert res.created == 0 and res.twins == 1 and res.assigned == 1 and res.hitos == 1
    assert HACK not in _names()
    with connection() as c:
        a = store.get_asunto(c, 1, beca)
        ev = store.evidence_of(c, 1, beca)
    assert a is not None and a.state_text == "aplicación enviada"
    assert "Hack Lisboa" in a.entities
    assert [e.inbox_id for e in ev] == [m] and ev[0].hito_text == "Aplicación enviada"


@pytest.mark.asyncio
async def test_parecido_por_significado_va_al_juez_y_si_afirma_redirige(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src = source()
    beca = asunto(BECA, kind="evento")
    _set(beca, description=BECA_DESC, entities=["Fundación", "Lisboa"])
    otro = asunto(OTRO, kind="programa")
    _set(otro, description=OTRO_DESC, entities=[])
    juez = _Juez(same=True)
    monkeypatch.setattr(gemelos, "_judge_client", lambda _uid: juez)
    m = msg(src, subject="You're on the list", from_addr="team@hack.org", occurred=_T0)
    with use_embedder(_vectors()):
        res = await run_assign(
            1, [m], client=FakeLLM(_resp(m, ents=["Hack"])), settings=AsuntosSettings()
        )
    assert res.created == 0 and res.twins == 1
    assert juez.calls == 1 and BECA in juez.prompts[0] and HACK in juez.prompts[0]
    with connection() as c:
        a = store.get_asunto(c, 1, beca)
        judged = c.execute(
            text("SELECT count(*) FROM llm_calls WHERE user_id = 1 AND purpose = 'asuntos_judge'")
        ).scalar_one()
    assert a is not None and HACK in a.aliases and "Hack" in a.entities
    assert a.name == BECA  # el nombre vigente no cambia
    assert judged >= 1


@pytest.mark.asyncio
async def test_gemelo_fuera_de_los_vecinos_mostrados_igual_redirige(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Al modelo le llegan pocos vecinos; el juez mira el catálogo entero. Si el gemelo no
    estaba entre los mostrados, el veredicto vale igual (antes se tiraba y nacía el duplicado)."""
    from memex.modules.asuntos import candidatos

    src = source()
    beca = asunto(BECA, kind="evento")
    _set(beca, description=BECA_DESC, entities=["Fundación", "Lisboa"])
    juez = _Juez(same=True, confidence=0.98)
    monkeypatch.setattr(gemelos, "_judge_client", lambda _uid: juez)
    monkeypatch.setattr(candidatos, "select_candidates", lambda *_a, **_k: [])
    m = msg(src, subject="You're on the list", from_addr="team@hack.org", occurred=_T0)
    with use_embedder(_vectors()):
        res = await run_assign(
            1, [m], client=FakeLLM(_resp(m, ents=["Hack"])), settings=AsuntosSettings()
        )
    assert res.created == 0 and res.twins == 1 and juez.calls == 1
    assert HACK not in _names()


@pytest.mark.asyncio
async def test_si_el_juez_dice_distinta_nace_el_nuevo(monkeypatch: pytest.MonkeyPatch) -> None:
    src = source()
    beca = asunto(BECA, kind="evento")
    _set(beca, description=BECA_DESC, entities=["Fundación"])
    juez = _Juez(same=False)
    monkeypatch.setattr(gemelos, "_judge_client", lambda _uid: juez)
    m = msg(src, subject="You're on the list", from_addr="team@hack.org", occurred=_T0)
    with use_embedder(_vectors()):
        res = await run_assign(
            1, [m], client=FakeLLM(_resp(m, ents=["Hack"])), settings=AsuntosSettings()
        )
    assert res.created == 1 and res.twins == 0 and juez.calls == 1
    assert HACK in _names()


@pytest.mark.asyncio
async def test_sin_juez_solo_valen_los_exactos() -> None:
    src = source()
    beca = asunto(BECA, kind="evento")
    _set(beca, description=BECA_DESC, entities=["Fundación", "Hack Lisboa"])
    m = msg(src, subject="You're on the list", from_addr="team@hack.org", occurred=_T0)
    with use_embedder(_vectors()):
        res = await run_assign(
            1,
            [m],
            client=FakeLLM(_resp(m, ents=["Fundación", "Hack Lisboa"])),
            settings=AsuntosSettings(),
        )
    assert res.created == 1 and res.twins == 0  # vecina semántica + 2 entidades, pero sin juez
    assert HACK in _names()


@pytest.mark.asyncio
async def test_entidades_en_comun_proponen_sin_vectores(monkeypatch: pytest.MonkeyPatch) -> None:
    src = source()
    beca = asunto(BECA, kind="evento")
    _set(beca, description=BECA_DESC, entities=["Fundación", "Hack Lisboa", "Guayo"])
    juez = _Juez(same=True)
    monkeypatch.setattr(gemelos, "_judge_client", lambda _uid: juez)
    m = msg(src, subject="You're on the list", from_addr="team@hack.org", occurred=_T0)
    with use_embedder(None):
        res = await run_assign(
            1,
            [m],
            client=FakeLLM(_resp(m, ents=["Hack Lisboa", "Guayo"])),
            settings=AsuntosSettings(),
        )
    assert res.created == 0 and res.twins == 1 and juez.calls == 1
    assert HACK not in _names()


def test_find_twin_candidates_reglas_baratas(conn: Any) -> None:
    beca = asunto(BECA, kind="evento")
    _set(beca, description=BECA_DESC, entities=["Fundación", "Hack Lisboa"])
    pagos = asunto("Pagos Hack Lisboa", kind="servicio")
    _set(pagos, description="", entities=["Hack Lisboa", "Fundación"])
    cand = asunto("HackLisboa 2026 satélite Bogotá", kind="hackathon", status="candidato")
    with connection() as c:
        cat = [a for a in store.list_asuntos(c, 1) if a.id in (beca, pagos, cand)]
    p = gemelos.Proposed("nuevo:1", HACK, "hackathon", HACK_DESC, ("Hack Lisboa", "Fundación"))
    with use_embedder(None):
        out = gemelos.find_twin_candidates(conn, 1, p, cat)
    ids = [c.asunto.id for c in out]
    assert beca in ids  # dos entidades en común
    assert pagos not in ids  # un servicio no se empareja con otra clase
    assert cand in ids  # candidato con un token distintivo compartido («lisboa»)
    assert all(not c.exact for c in out)
    # alias igual: exacto y único
    _set(beca, description=BECA_DESC, entities=[], aliases=(HACK,))
    with connection() as c:
        cat = [a for a in store.list_asuntos(c, 1) if a.id in (beca, pagos, cand)]
    with use_embedder(None):
        out = gemelos.find_twin_candidates(conn, 1, p, cat)
    assert [(c.asunto.id, c.exact) for c in out] == [(beca, True)]


def test_nombre_casi_igual_llega_al_juez_y_pares_semanticos(conn: Any) -> None:
    """«Proyecto Riuzo» contra «Proyecto Rizo»: sin palabra en común ni parecido suficiente para
    el modelo chico, pero una letra de diferencia → candidato para el juez (nunca exacto). Y el
    curador recibe los pares por significado del modelo de fichas."""
    rizo = asunto("Proyecto Rizo", kind="proyecto")
    _set(rizo, description="Desarrollo del proyecto con el grupo", entities=["Grupo Hack"])
    otro = asunto(OTRO, kind="programa")
    _set(otro, description=OTRO_DESC, entities=[])
    with connection() as c:
        cat = [a for a in store.list_asuntos(c, 1) if a.id in (rizo, otro)]
    p = gemelos.Proposed("nuevo:1", "Proyecto Riuzo", "proyecto", "Discusión del pitch", ())
    with use_embedder(None):
        out = gemelos.find_twin_candidates(conn, 1, p, cat)
    assert [(c.asunto.id, c.exact) for c in out] == [(rizo, False)]
    assert "riuzo~rizo" in out[0].reason
    # Pares por significado: con vectores fijos, Beca y Hack se parecen (0,95·…) y el curso no.
    beca = asunto(BECA, kind="evento")
    _set(beca, description=BECA_DESC, entities=[])
    hack = asunto(HACK, kind="hackathon")
    _set(hack, description=HACK_DESC, entities=[])
    with connection() as c:
        todos = [a for a in store.list_asuntos(c, 1) if a.id in (rizo, otro, beca, hack)]
        with use_embedder(_vectors()):
            pares = gemelos.semantic_pairs(c, 1, todos, floor=0.6)
        with use_embedder(None):
            assert gemelos.semantic_pairs(c, 1, todos) == {}
    assert set(pares) == {(min(beca, hack), max(beca, hack))}
    assert pares[(min(beca, hack), max(beca, hack))] > 0.9
