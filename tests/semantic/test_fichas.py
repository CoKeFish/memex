"""Fichas de mensaje (`memex.semantic.fichas`) y vecinos entre todo lo guardado
(`memex.semantic.neighbors`): la ficha sale de la respuesta del extractor, se guarda una vez por
mensaje, se embebe con el modelo de fichas y cualquier registro puede preguntar por sus vecinos."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from memex.core.inbox import insert_record
from memex.core.source import SourceRecord
from memex.db import connection
from memex.modules.contract import parse_items
from memex.semantic.embedder import FixedEmbedder, use_embedder
from memex.semantic.fichas import (
    SLUG_INBOX,
    Ficha,
    embed_missing,
    forget_fichas,
    parse_fichas,
    read_fichas,
    save_fichas,
)
from memex.semantic.neighbors import nearest, nearest_to, nearest_to_text


def _seed_inbox(source_id: int, ext: str) -> int:
    with connection() as c:
        insert_record(
            c,
            user_id=1,
            source_id=source_id,
            record=SourceRecord(
                external_id=ext,
                occurred_at=datetime(2026, 5, 23, 10, 0, tzinfo=UTC),
                payload={"subject": f"asunto {ext}", "body_text": "texto"},
                dedupe_keys=[],
            ),
        )
        return int(
            c.execute(
                text("SELECT id FROM inbox WHERE external_id = :e AND user_id = 1"), {"e": ext}
            ).scalar_one()
        )


# --- parseo ------------------------------------------------------------------------ #


def test_parse_fichas_by_id_and_burst_ids_within_lote() -> None:
    content = json.dumps(
        {
            "tareas": [],
            "fichas": [
                {
                    "ids": [11, 12],
                    "asunto": "  Curso de inglés   intensivo ",
                    "organizacion": "Instituto X",
                    "tipo": "confirmación",
                    "claves": ["matrícula", "Matrícula", "nivel B1", 7, ""],
                },
                {"id": 13, "asunto": "Pago de servicio", "claves": "no es lista"},
                {"id": 99, "asunto": "fuera del lote"},
                {"id": 14, "asunto": ""},
                "basura",
            ],
        }
    )
    fichas = parse_fichas(content, lote=[11, 12, 13, 14])
    assert set(fichas) == {11, 12, 13}
    assert fichas[11] is fichas[12]
    assert fichas[11].asunto == "Curso de inglés intensivo"
    # duplicadas por mayúsculas se funden; lo que no es texto se descarta
    assert fichas[11].claves == ("matrícula", "nivel B1", "7")
    assert fichas[13].claves == () and fichas[13].organizacion == ""
    assert (
        fichas[11].text()
        == "Asunto: Curso de inglés intensivo. Organización: Instituto X. Tipo: confirmación. "
        "Claves: matrícula, nivel B1, 7"
    )
    assert fichas[13].text() == "Asunto: Pago de servicio"


def test_parse_fichas_is_defensive() -> None:
    assert parse_fichas("no json", lote=[1]) == {}
    assert parse_fichas("[1,2]", lote=[1]) == {}
    assert parse_fichas('{"items": []}', lote=[1]) == {}
    assert parse_fichas('{"fichas": {"items": [{"id": 1, "asunto": "a"}]}}', lote=[1]) == {
        1: Ficha("a")
    }


def test_parse_items_ignores_fichas_when_items_key_is_missing() -> None:
    # Un modelo que devuelve la lista bajo otra clave: `fichas` no debe confundirse con los items.
    content = json.dumps(
        {"tareas": [{"title": "x", "source_inbox_ids": [1]}], "fichas": [{"id": 1, "asunto": "a"}]}
    )
    assert parse_items(content) == [{"title": "x", "source_inbox_ids": [1]}]


# --- guardado + vector --------------------------------------------------------------- #

_FICHA_A = (
    "asunto: curso de inglés. organización: instituto x. tipo: confirmación. "
    "claves: matrícula, nivel b1"
)
V = {
    _FICHA_A: [1.0, 0.9, 0.0, 0.0],
    "asunto: curso de inglés. tipo: factura. claves: pago, nivel b1": [0.9, 1.0, 0.0, 0.0],
    "asunto: cobro del servidor. tipo: factura": [0.0, 0.0, 1.0, 0.1],
    "curso de inglés": [0.95, 0.95, 0.0, 0.0],
}


def test_save_first_wins_embeds_only_new_and_forget_clears(
    conn: Any, seed_source: dict[str, Any]
) -> None:
    a, b, c = (_seed_inbox(seed_source["id"], e) for e in ("fa", "fb", "fc"))
    emb = FixedEmbedder(V)
    f_a = Ficha("Curso de inglés", "Instituto X", "confirmación", ("matrícula", "nivel B1"))
    f_b = Ficha("Curso de inglés", "", "factura", ("pago", "nivel B1"))
    with use_embedder(emb):
        assert save_fichas(conn, 1, {a: f_a, b: f_b}, llm_call_id=None) == 2
        assert emb.calls == 1
        # la segunda llamada del mismo lote (otra unidad) trae otra ficha para `a`: no la pisa
        assert (
            save_fichas(
                conn, 1, {a: Ficha("Otra cosa"), c: Ficha("Cobro del servidor", tipo="factura")}
            )
            == 1
        )
        assert read_fichas(conn, 1, [a, b, c])[a] == f_a
        vecs = conn.execute(
            text("SELECT ref_id FROM semantic_vectors WHERE slug = :s ORDER BY ref_id"),
            {"s": SLUG_INBOX},
        ).all()
        assert [int(r[0]) for r in vecs] == sorted([a, b, c])
        assert forget_fichas(conn, 1, [a]) == 1
        assert a not in read_fichas(conn, 1, [a, b, c])
        assert (
            conn.execute(
                text("SELECT count(*) FROM semantic_vectors WHERE slug = :s AND ref_id = :r"),
                {"s": SLUG_INBOX, "r": a},
            ).scalar_one()
            == 0
        )


def test_save_without_embedder_then_embed_missing(conn: Any, seed_source: dict[str, Any]) -> None:
    a = _seed_inbox(seed_source["id"], "fx")
    with use_embedder(None):
        assert save_fichas(conn, 1, {a: Ficha("Cobro del servidor", tipo="factura")}) == 1
        assert embed_missing(conn, 1) == 0  # apagado: no hay con qué
    emb = FixedEmbedder(V)
    with use_embedder(emb):
        assert embed_missing(conn, 1) == 1
        assert embed_missing(conn, 1) == 0  # ya está


# --- vecinos entre todo lo guardado ----------------------------------------------------- #


def test_nearest_to_and_nearest_to_text(conn: Any, seed_source: dict[str, Any]) -> None:
    a, b, c = (_seed_inbox(seed_source["id"], e) for e in ("na", "nb", "nc"))
    emb = FixedEmbedder(V)
    with use_embedder(emb):
        save_fichas(
            conn,
            1,
            {
                a: Ficha(
                    "Curso de inglés", "Instituto X", "confirmación", ("matrícula", "nivel B1")
                ),
                b: Ficha("Curso de inglés", "", "factura", ("pago", "nivel B1")),
                c: Ficha("Cobro del servidor", tipo="factura"),
            },
        )
        near = nearest_to(conn, 1, slug_from=SLUG_INBOX, ref_id=a, slug_to=SLUG_INBOX, k=5)
        assert [n.ref_id for n in near] == [b, c]  # el propio no compite; de mayor a menor
        assert near[0].score > 0.9 > near[1].score
        # con piso
        assert [
            n.ref_id
            for n in nearest_to(
                conn, 1, slug_from=SLUG_INBOX, ref_id=a, slug_to=SLUG_INBOX, k=5, min_score=0.5
            )
        ] == [b]
        # un texto suelto busca vecinos entre los mensajes (la ficha nueva antes de guardarla)
        near_t = nearest_to_text(conn, 1, query="Curso de inglés", slug_to=SLUG_INBOX, k=2)
        assert [n.ref_id for n in near_t] == [a, b] or [n.ref_id for n in near_t] == [b, a]
        # alcance acotado y exclusión explícita
        q = emb.embed(["Curso de inglés"])[0]
        assert [
            n.ref_id
            for n in nearest(conn, 1, slug=SLUG_INBOX, query=q, model=emb.model, k=5, scope_ids=[c])
        ] == [c]
        assert [
            n.ref_id
            for n in nearest(
                conn, 1, slug=SLUG_INBOX, query=q, model=emb.model, k=5, exclude=[a, b]
            )
        ] == [c]
        # sin registro embebido → vacío, nada falla
        assert (
            nearest_to(conn, 1, slug_from=SLUG_INBOX, ref_id=999_999, slug_to=SLUG_INBOX, k=3) == []
        )
    with use_embedder(None):
        assert nearest_to(conn, 1, slug_from=SLUG_INBOX, ref_id=a, slug_to=SLUG_INBOX, k=3) == []
