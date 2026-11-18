"""Barrido de duplicados del catálogo (selección y juez falsos, sin embedder).

Dos etapas: la selección general elige qué pares evaluar y el juez los decide uno a uno. Nombre o
alias igual funde sin juez (aunque la selección no corra) y queda el de más evidencia; solo llega
al juez lo que eligió la selección; un «distintos» se recuerda; un asunto y su subasunto no son
par; sin `apply` no se toca nada; tras fundir, las tareas de los dos quedan en el superviviente.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.modules.asuntos import duplicados, store
from memex.semantic.embedder import use_embedder
from tests.asuntos._seed import FakeLLM, asunto, evidence, source


@pytest.fixture(autouse=True)
def _sin_embedder() -> Iterator[None]:
    with use_embedder(None):
        yield


@pytest.fixture(autouse=True)
def _sin_codex(monkeypatch: pytest.MonkeyPatch) -> None:
    """La selección real es codex: en los tests no elige nada salvo que el test pase `ask`."""

    async def _nada(*_: Any, **__: Any) -> tuple[str, Any, int]:
        return '{"sospechas": []}', None, 0

    monkeypatch.setattr(duplicados, "_preguntar_seleccion", _nada)


def _elige(*grupos: tuple[int, ...]) -> Any:
    """Selección falsa: devuelve esos grupos y guarda el prompt que vio."""

    async def ask(prompt: str) -> str:
        ask.prompts.append(prompt)  # type: ignore[attr-defined]
        return json.dumps(
            {"sospechas": [{"ids": [f"A{i}" for i in g], "motivo": "prueba"} for g in grupos]}
        )

    ask.prompts = []  # type: ignore[attr-defined]
    return ask


def _chat(src: int, chat: str, texto: str) -> int:
    payload = {"chat_id": chat, "chat_title": chat, "chat_kind": "group", "text": texto}
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    "VALUES (1, :s, :e, :o, CAST(:p AS JSONB)) RETURNING id"
                ),
                {
                    "s": src,
                    "e": f"chat-{chat}-{datetime.now(UTC).timestamp()}",
                    "o": datetime.now(UTC),
                    "p": json.dumps(payload),
                },
            ).scalar_one()
        )


def _alias(aid: int, alias: str) -> None:
    with connection() as c:
        c.execute(
            text("UPDATE mod_asuntos SET aliases = aliases || CAST(:a AS TEXT[]) WHERE id = :i"),
            {"a": [alias], "i": aid},
        )


def _merged_into(aid: int) -> int | None:
    with connection() as c:
        v = c.execute(text("SELECT merged_into_id FROM mod_asuntos WHERE id = :i"), {"i": aid})
        return v.scalar()


def _verdict(same: bool, conf: float = 0.95) -> str:
    return json.dumps({"same": same, "confidence": conf, "reason": "prueba"})


def test_alias_igual_funde_sin_juez_y_queda_el_de_mas_evidencia(conn: Any) -> None:
    src = source()
    viejo = asunto("Programa Faro de Embajadores")
    _alias(viejo, "Faro Embajadores LATAM")
    for i in range(3):
        evidence(viejo, _chat(src, "faro-grupo", f"mensaje largo del programa número {i}"))
    cascaron = asunto("Faro Embajadores LATAM")
    juez = FakeLLM()
    st = asyncio.run(duplicados.barrer(1, apply=True, judge=juez))
    assert st.fundidos == 1 and juez.prompts == []
    assert _merged_into(cascaron) == viejo


def test_sin_aplicar_solo_propone(conn: Any) -> None:
    a = asunto("Club Lunar de Lectura")
    asunto("Lectura Club Lunar")
    _alias(a, "Lectura Club Lunar")
    st = asyncio.run(duplicados.barrer(1, apply=False, judge=FakeLLM()))
    assert [d.same for d in st.decisiones] == [True] and st.fundidos == 0
    with connection() as c:
        assert all(x.merged_into_id is None for x in store.list_asuntos(c, 1, limit=100))


def test_la_seleccion_elige_y_el_juez_funde_con_sus_tareas(conn: Any) -> None:
    src = source()
    proyecto = asunto("Proyecto Nébula", kind="proyecto")
    for i in range(4):
        evidence(proyecto, _chat(src, "grupo-nebula", f"avance del proyecto, parte número {i}"))
    plataforma = asunto("Plataforma de servicios para todos", kind="proyecto")
    for i in range(2):
        evidence(
            plataforma, _chat(src, "grupo-nebula", f"la plataforma tiene que tener flujos {i}")
        )
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO mod_tareas (user_id, title, status, origin, asunto_id) "
                "VALUES (1, 'Definir los flujos de la plataforma', 'pendiente', 'manual', :a)"
            ),
            {"a": plataforma},
        )
    otro = asunto("Curso de cerámica", kind="programa")
    juez = FakeLLM(_verdict(True))
    sel = _elige((proyecto, plataforma))
    st = asyncio.run(duplicados.barrer(1, apply=True, judge=juez, ask=sel))
    assert st.seleccionados == 1 and len(juez.prompts) == 1
    assert st.decisiones[0].par.motivo.startswith("selección")
    # la selección vio el catálogo entero, el juez solo el par elegido
    assert "Curso de cerámica" in sel.prompts[0] and f"A{otro}" in sel.prompts[0]
    assert "Curso de cerámica" not in juez.prompts[0]
    assert "Proyecto Nébula" in juez.prompts[0] and "Plataforma de servicios" in juez.prompts[0]
    assert _merged_into(plataforma) == proyecto
    with connection() as c:
        dueño = c.execute(
            text(
                "SELECT asunto_id FROM mod_tareas "
                "WHERE title = 'Definir los flujos de la plataforma'"
            )
        ).scalar()
    assert dueño == proyecto


def test_distintos_se_recuerda_y_no_se_vuelve_a_preguntar(conn: Any) -> None:
    src = source()
    a = asunto("Cita de control 3 de febrero", kind="servicio")
    b = asunto("Cita de control 10 de marzo", kind="servicio")
    for aid in (a, b):
        evidence(aid, _chat(src, "consultorio", f"confirmamos su cita de control del asunto {aid}"))
    juez = FakeLLM(_verdict(False, 0.9))
    asyncio.run(duplicados.barrer(1, apply=True, judge=juez, ask=_elige((a, b))))
    assert len(juez.prompts) == 1 and _merged_into(a) is None and _merged_into(b) is None
    otra = FakeLLM()
    st = asyncio.run(duplicados.barrer(1, apply=True, judge=otra, ask=_elige((a, b))))
    assert otra.prompts == [] and st.recordados == 1


class _JuezSinCuota:
    llamadas = 0

    async def complete(self, *_: Any, **__: Any) -> Any:
        from memex.llm import LLMDeferError

        type(self).llamadas += 1
        raise LLMDeferError(0, "usage limit")


def test_sin_cuota_funde_los_exactos_y_deja_el_resto_para_despues(conn: Any) -> None:
    src = source()
    a = asunto("Club Solar de Ajedrez")
    b = asunto("Ajedrez Club Solar")
    _alias(a, "Ajedrez Club Solar")
    huerta: list[int] = []
    for name in ("Huerta comunitaria del barrio", "Siembra en la terraza del edificio"):
        x = asunto(name, kind="proyecto")
        huerta.append(x)
        for i in range(2):
            evidence(x, _chat(src, "grupo-huerta", f"mensaje del grupo de la huerta {name} {i}"))
    _JuezSinCuota.llamadas = 0
    st = asyncio.run(
        duplicados.barrer(1, apply=True, judge=_JuezSinCuota(), ask=_elige(tuple(huerta)))
    )
    assert _merged_into(b) == a and st.fundidos == 1
    assert st.diferidos == 1 and _JuezSinCuota.llamadas == 1


def test_dos_cerrados_no_se_comparan(conn: Any) -> None:
    a = asunto("Feria Andina de Robótica", status="cerrado")
    b = asunto("Robótica Feria Andina", status="cerrado")
    _alias(a, "Robótica Feria Andina")
    with connection() as c:
        c.execute(
            text("UPDATE mod_asuntos SET closed_at = NOW() WHERE id IN (:a, :b)"), {"a": a, "b": b}
        )
    st = asyncio.run(duplicados.barrer(1, apply=True, judge=FakeLLM()))
    assert st.pares == 0 and _merged_into(b) is None


def test_lo_que_la_seleccion_no_elige_no_llega_al_juez(conn: Any) -> None:
    src = source()
    for name in ("Huerta comunitaria del barrio", "Siembra en la terraza del edificio"):
        x = asunto(name, kind="proyecto")
        for i in range(2):
            evidence(x, _chat(src, "grupo-huerta", f"mensaje del grupo de la huerta {name} {i}"))
    juez = FakeLLM()
    st = asyncio.run(duplicados.barrer(1, apply=True, judge=juez, ask=_elige()))
    assert juez.prompts == [] and st.pares == 0 and st.seleccion_ok


def test_sin_seleccion_solo_los_exactos(conn: Any) -> None:
    from memex.webcontext.client import WebContextError

    a = asunto("Club Solar de Ajedrez")
    b = asunto("Ajedrez Club Solar")
    _alias(a, "Ajedrez Club Solar")

    async def sin_cuota(_prompt: str) -> str:
        raise WebContextError(0, "usage limit")

    juez = FakeLLM()
    st = asyncio.run(duplicados.barrer(1, apply=True, judge=juez, ask=sin_cuota))
    assert not st.seleccion_ok and st.fundidos == 1 and _merged_into(b) == a
    assert juez.prompts == []


def test_un_asunto_y_su_subasunto_no_son_par(conn: Any) -> None:
    curso = asunto("Curso de inglés intensivo", kind="programa")
    prueba = asunto("Prueba de nivel del curso de inglés", kind="tramite")
    with connection() as c:
        store.set_parent(c, 1, prueba, curso, source="manual")
    juez = FakeLLM()
    st = asyncio.run(duplicados.barrer(1, apply=True, judge=juez, ask=_elige((curso, prueba))))
    assert st.seleccionados == 1 and st.pares == 0 and juez.prompts == []


def test_parse_sospechas_abre_grupos_en_pares_y_descarta_ids_ajenos() -> None:
    raw = json.dumps(
        {
            "sospechas": [
                {"ids": ["A3", "A1", "A2", "A99"], "motivo": "mismo curso"},
                {"ids": ["A5"]},
            ]
        }
    )
    pares = duplicados.parse_sospechas(raw, {1, 2, 3, 5})
    assert {(p.a, p.b) for p in pares} == {(1, 2), (1, 3), (2, 3)}
    assert all(p.motivo == "selección: mismo curso" for p in pares)
    assert duplicados.parse_sospechas("no es json", {1}) == []
