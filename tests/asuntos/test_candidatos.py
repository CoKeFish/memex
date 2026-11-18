"""Candidatos del asignador (`asuntos.candidatos`): al modelo le llegan los asuntos VECINOS de los
mensajes del lote (por vector de ficha y por los asuntos de los mensajes parecidos), no el
catálogo entero. Sin embedder o con k=0, el catálogo entero; lo ya adherido siempre entra."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.modules.asuntos import candidatos, store
from memex.modules.asuntos.adhesion import load_messages
from memex.modules.asuntos.assign import run_assign
from memex.modules.asuntos.settings import AsuntosSettings, get_settings, upsert_settings
from memex.semantic.embedder import FixedEmbedder, use_embedder
from memex.semantic.fichas import SLUG_INBOX, Ficha, save_fichas
from tests.asuntos._seed import FakeLLM, asunto, evidence, msg, source

_T0 = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)

# Espacio de 4 ejes: inglés, Saber Pro, servidor, otra cosa.
_INGLES = [1.0, 0.0, 0.0, 0.0]
_SABER = [0.0, 1.0, 0.0, 0.0]
_SERVIDOR = [0.0, 0.0, 1.0, 0.0]
_OTRO = [0.0, 0.0, 0.0, 1.0]


def _vectors() -> FixedEmbedder:
    return FixedEmbedder(
        {
            # fichas de asuntos (asunto_ficha_text) → se dan por nombre con el molde de la ficha
            "asunto: curso de inglés. tipo: programa": _INGLES,
            "asunto: saber pro. tipo: tramite": _SABER,
            "asunto: servidor. tipo: servicio": _SERVIDOR,
            "asunto: otra cosa. tipo: programa": _OTRO,
            # fichas de mensajes
            "asunto: matrícula nivel b1. tipo: confirmación": [0.9, 0.1, 0.0, 0.0],
            "asunto: certificado saber pro. tipo: solicitud": [0.1, 0.9, 0.0, 0.0],
            # texto crudo (sin ficha): remitente: asunto. cuerpo
            "org <org@example.org>: factura del servidor. pago mensual": [0.0, 0.0, 0.95, 0.05],
        }
    )


def _views(ids: list[int]) -> list[Any]:
    with connection() as c:
        return load_messages(c, 1, ids, body_chars=900)


def test_asunto_ficha_text_shape() -> None:
    with connection() as c:
        aid = store.create_asunto(
            c,
            1,
            name="Curso de inglés",
            kind="programa",
            description="Clases de lunes a viernes",
            entities=["Instituto X"],
        )
    with connection() as c:
        a = next(x for x in store.list_asuntos(c, 1) if x.id == aid)
    assert candidatos.asunto_ficha_text(a) == (
        "Asunto: Curso de inglés. Tipo: programa. Claves: Instituto X. Clases de lunes a viernes"
    )


def test_select_candidates_por_vector_y_por_mensajes_vecinos(conn: Any) -> None:
    src = source()
    ingles = asunto("Curso de inglés", kind="programa")
    saber = asunto("Saber Pro", kind="tramite")
    servidor = asunto("Servidor", kind="servicio")
    otro = asunto("Otra cosa", kind="programa")
    # Un mensaje YA asignado a Saber Pro, con ficha: su vecino lo arrastra por la segunda vía.
    viejo = msg(src, subject="Certificado", from_name="Org", body="x", occurred=_T0)
    evidence(saber, viejo)
    nuevo_a = msg(src, subject="Matrícula", from_name="Org", body="x", occurred=_T0)
    # Sin ficha: se embebe el texto crudo al vuelo («Org: Factura del servidor. pago mensual»).
    nuevo_b = msg(
        src, subject="Factura del servidor", from_name="Org", body="pago mensual", occurred=_T0
    )
    emb = _vectors()
    with use_embedder(emb):
        with connection() as c:
            save_fichas(
                c,
                1,
                {
                    viejo: Ficha("Certificado Saber Pro", tipo="solicitud"),
                    nuevo_a: Ficha("Matrícula nivel B1", tipo="confirmación"),
                },
            )
        with connection() as c:
            cat = store.catalog(c, 1, closed_window_days=60)
            assert {a.id for a in cat} == {ingles, saber, servidor, otro}
            shown = candidatos.select_candidates(c, 1, cat, _views([nuevo_a, nuevo_b]), k=1)
        ids = {a.id for a in shown}
        # inglés: vecino por vector de la ficha de `nuevo_a`; saber: asunto del mensaje vecino
        # (`viejo`); servidor: por el texto crudo de `nuevo_b`. «Otra cosa» no se parece a nada.
        assert ids == {ingles, saber, servidor}
        assert [a.id for a in shown] == [a.id for a in cat if a.id in ids]  # orden del catálogo
        with connection() as c:
            # los asuntos quedaron embebidos con el modelo de fichas (slug compartido, otro modelo)
            n = c.execute(
                text("SELECT count(*) FROM semantic_vectors WHERE slug = 'asuntos' AND model = :m"),
                {"m": emb.model},
            ).scalar_one()
            assert n == 4
            # el texto crudo no se guarda como vector del mensaje
            assert (
                c.execute(
                    text("SELECT count(*) FROM semantic_vectors WHERE slug = :s AND ref_id = :r"),
                    {"s": SLUG_INBOX, "r": nuevo_b},
                ).scalar_one()
                == 0
            )
        # k=0 → catálogo entero; un mensaje ya adherido mete su asunto aunque no se parezca.
        with connection() as c:
            assert len(candidatos.select_candidates(c, 1, cat, _views([nuevo_a]), k=0)) == 4
            views = [replace(_views([nuevo_a])[0], preassigned=otro, preassigned_method="llave")]
            shown2 = candidatos.select_candidates(c, 1, cat, views, k=1)
            assert {a.id for a in shown2} == {ingles, saber, otro}
    # Sin embedder: catálogo entero, nada falla.
    with use_embedder(None), connection() as c:
        assert len(candidatos.select_candidates(c, 1, cat, _views([nuevo_a]), k=5)) == 4


@pytest.mark.asyncio
async def test_run_assign_muestra_solo_candidatos_y_rechaza_ids_fuera(conn: Any) -> None:
    """El prompt lleva solo los asuntos vecinos; una respuesta con un asunto que el modelo no
    vio no se asienta (es inventado)."""
    src = source()
    ingles = asunto("Curso de inglés", kind="programa")
    otro = asunto("Otra cosa", kind="programa")
    m = msg(src, subject="Matrícula", from_name="Org", body="x", occurred=_T0)
    emb = _vectors()
    with use_embedder(emb):
        with connection() as c:
            save_fichas(c, 1, {m: Ficha("Matrícula nivel B1", tipo="confirmación")})
        llm = FakeLLM(
            f'{{"asignaciones": [{{"inbox_id": {m}, "asunto": "A{otro}", "confianza": 0.9}}]}}'
        )
        res = await run_assign(1, [m], client=llm, settings=AsuntosSettings(candidates_k=1))
    assert f"A{ingles}" in llm.prompts[0] and f"A{otro}" not in llm.prompts[0]
    assert res.assigned == 0  # «Otra cosa» no estaba entre los candidatos → no vale
    with connection() as c:
        assert store.asuntos_of_inbox(c, 1, m) == []


def test_candidates_k_setting_roundtrip(conn: Any) -> None:
    assert get_settings(conn, 1).candidates_k == 5
    assert upsert_settings(conn, 1, candidates_k=0).candidates_k == 0
    assert get_settings(conn, 1).candidates_k == 0
    with pytest.raises(ValueError):
        upsert_settings(conn, 1, candidates_k=99)
