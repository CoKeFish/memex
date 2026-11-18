"""Dedup FASE 1 por NOMBRE: forma compacta del título, nombre propio contenido y parecido por
significado (embeddings) con fechas solapadas. Caso real (2026-09-30): seis registros del mismo
hackathon escrito distinto en cada correo («Hack Marathon», «HackMarathon 2026», «HackMarathon
Lisboa 2026»…) convivían sin llegar nunca al juez."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, time
from typing import Any

from sqlalchemy import text

from memex.modules.calendar.dedup import DedupRow, mark_duplicates
from memex.semantic.embedder import FixedEmbedder, use_embedder


def _row(
    event_id: int,
    title: str,
    *,
    starts_on: date = date(2026, 10, 25),
    ends_on: date | None = None,
    start_time: time | None = None,
) -> DedupRow:
    return DedupRow(
        event_id=event_id,
        title=title,
        location="",
        starts_on=starts_on,
        ends_on=ends_on,
        start_time=start_time,
        end_time=None,
    )


def test_titulo_compacto_junta_el_nombre_escrito_junto_o_separado() -> None:
    a = _row(1, "Hack Marathon", ends_on=date(2026, 10, 26))
    b = _row(2, "HackMarathon 2026", starts_on=date(2026, 10, 24), ends_on=date(2026, 10, 29))
    with use_embedder(None):
        pairs = mark_duplicates([b], [a])
    assert [(p.a_id, p.b_id, p.reason) for p in pairs] == [(1, 2, "time+title")]


def test_nombre_propio_contenido_con_fechas_solapadas() -> None:
    a = _row(1, "Hack Marathon", ends_on=date(2026, 10, 26))
    b = _row(2, "HackMarathon Lisboa 2026", ends_on=date(2026, 10, 26))
    with use_embedder(None):
        pairs = mark_duplicates([b], [a])
    assert [(p.a_id, p.b_id, p.reason) for p in pairs] == [(1, 2, "time+contained-name")]
    # un contenido corto es casualidad («Cena» dentro de «Cena de premios»… no: ≥ 8 letras)
    c = _row(3, "Cena", start_time=time(20, 0))
    d = _row(4, "Cena de premios del club", start_time=time(20, 0))
    with use_embedder(None):
        assert mark_duplicates([d], [c]) == []


def test_mismo_chat_misma_hora_aproximada_es_par_aunque_el_titulo_no_se_parezca() -> None:
    """La cita programada en la conversación y el recordatorio de la clínica con otro título
    (2026-09-30): 17:30 vs 17:00, mismo chat → al juez. Otro chat o distinto día, no."""
    chat = "15:57"
    # títulos sin nada en común (ni texto parecido ni tokens de ≥ 5 letras): solo el chat los une
    a = _row(1, "Agendado para el miércoles", start_time=time(17, 30))
    b = _row(2, "Control con la Dra. Pérez", start_time=time(17, 0))
    a, b = replace(a, context=chat), replace(b, context=chat)
    with use_embedder(None):
        pairs = mark_duplicates([b], [a])
    assert [(p.a_id, p.b_id, p.reason) for p in pairs] == [(1, 2, "same-chat+near-start")]
    # uno sin hora, mismo chat y día: también
    c = replace(_row(3, "Turno"), context=chat)
    with use_embedder(None):
        assert [p.reason for p in mark_duplicates([c], [b])] == ["same-chat+near-start"]
    # otro chat, o el mismo chat pero a dos horas: no
    with use_embedder(None):
        assert mark_duplicates([replace(b, context="15:99")], [a]) == []
        d = replace(_row(4, "Control con la Dra. Pérez", start_time=time(19, 30)), context=chat)
        assert mark_duplicates([d], [a]) == []


def test_recheck_lee_el_chat_de_origen(conn: Any) -> None:
    """`recheck_candidates` arma el contexto («fuente:chat») desde el mensaje de procedencia."""
    from memex.modules.calendar.module import recheck_candidates

    src = int(
        conn.execute(
            text(
                "INSERT INTO sources (user_id, name, type) "
                "VALUES (1, 'wa', 'whatsapp') RETURNING id"
            )
        ).scalar_one()
    )
    ids = [
        int(
            conn.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    "VALUES (1, :s, :e, NOW(), CAST(:p AS JSONB)) RETURNING id"
                ),
                {"s": src, "e": f"m{n}", "p": json.dumps({"chat_id": "c1", "text": "cita"})},
            ).scalar_one()
        )
        for n in range(2)
    ]
    for iid, title, hhmm in (
        (ids[0], "Agendado para el miércoles", "17:30"),
        (ids[1], "Control con la Dra. Pérez", "17:00"),
    ):
        conn.execute(
            text(
                "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, starts_on, "
                "start_time, commitment) VALUES (1, ARRAY[:i]::bigint[], :t, '2026-09-30', :h, "
                "'confirmado')"
            ),
            {"i": iid, "t": title, "h": hhmm},
        )
    with use_embedder(None):
        out = recheck_candidates(conn, 1)
    assert out["new_candidates"] == 1
    reason = conn.execute(text("SELECT reason FROM mod_calendar_dedup_candidates")).scalar_one()
    assert reason == "same-chat+near-start"


def test_parecido_por_significado_manda_el_par_al_juez() -> None:
    # los tres el mismo día, todo el día: sin hora que comparar y sin tokens en común de ≥ 5
    # letras entre «Taller de cocina» y «Cita médica»; solo el significado distingue
    a = _row(1, "Taller de cocina")
    b = _row(2, "Clase de cocina")
    c = _row(3, "Cita médica")
    emb = FixedEmbedder(
        {
            "taller de cocina": [1.0, 0.1, 0.0],
            "clase de cocina": [0.9, 0.2, 0.0],
            "cita médica": [0.0, 0.0, 1.0],
        }
    )
    with use_embedder(emb):
        pairs = mark_duplicates([b, c], [a])
    assert [(p.a_id, p.b_id, p.reason) for p in pairs] == [(1, 2, "time+semantic")]
    assert pairs[0].score >= 0.5
    # sin embedder no hay señal semántica: el par no existe y nada se rompe
    with use_embedder(None):
        assert mark_duplicates([b], [a]) == []


def test_el_lugar_entra_en_el_significado() -> None:
    """Dos ferias artesanales el mismo día en universidades distintas: por título solo se
    parecen; con el lugar, no. Lo que se embebe es «título. lugar» (caso real, 2026-10-03)."""
    a = replace(_row(1, "Feria artesanal"), location="Plaza Mayor")
    b = replace(_row(2, "Mercado agroecológico"), location="Parque del Río")
    c = replace(_row(3, "Mercado agroecológico"), location="Plaza Mayor, centro histórico")
    emb = FixedEmbedder(
        {
            "feria artesanal. plaza mayor": [1.0, 0.0, 0.0],
            "mercado agroecológico. parque del río": [0.0, 1.0, 0.0],
            "mercado agroecológico. plaza mayor, centro histórico": [0.9, 0.1, 0.0],
        }
    )
    with use_embedder(emb):
        assert mark_duplicates([b], [a]) == []
        pairs = mark_duplicates([c], [a])
    assert [(p.a_id, p.b_id, p.reason) for p in pairs] == [(1, 3, "time+semantic")]
