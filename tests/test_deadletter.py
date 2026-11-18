"""Dead-letter de los workers LLM (gap c): contador de fallos, flip a 'review', list, requeue.

Contra la DB sembrada (sin red): ejercita memex.core.deadletter directo.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from memex.core.deadletter import (
    MAX_WORK_ATTEMPTS,
    STAGE_EXTRACT,
    STAGE_RELEVANCE,
    STAGE_SUMMARIZE,
    clear_failures,
    list_review,
    record_failures,
    requeue,
    sweep_resolved,
)
from memex.db import connection
from memex.relevance.verdicts import VerdictItem, insert_verdicts


def _new_source(name: str = "dl-src", source_type: str = "imap") -> int:
    with connection() as c:
        sid = c.execute(
            text("INSERT INTO sources (user_id, name, type) VALUES (1, :n, :t) RETURNING id"),
            {"n": name, "t": source_type},
        ).scalar()
    assert sid is not None
    return int(sid)


def _seed_inbox(source_id: int, ext: str) -> int:
    with connection() as c:
        iid = c.execute(
            text(
                """
                INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload)
                VALUES (1, :sid, :eid, :occ, CAST('{}' AS JSONB)) RETURNING id
                """
            ),
            {"sid": source_id, "eid": ext, "occ": datetime(2026, 5, 28, 12, 0, tzinfo=UTC)},
        ).scalar()
    assert iid is not None
    return int(iid)


def _row(stage: str, inbox_id: int) -> dict[str, Any] | None:
    with connection() as c:
        r = (
            c.execute(
                text(
                    "SELECT attempts, status FROM work_item_failures "
                    "WHERE stage = :s AND inbox_id = :i"
                ),
                {"s": stage, "i": inbox_id},
            )
            .mappings()
            .first()
        )
    return dict(r) if r is not None else None


def test_failures_increment_then_flip_to_review() -> None:
    iid = _seed_inbox(_new_source(), "m1")
    for n in range(1, MAX_WORK_ATTEMPTS):  # 1 .. MAX-1 → todavía 'failing'
        record_failures(1, STAGE_EXTRACT, [iid], f"boom {n}")
        assert _row(STAGE_EXTRACT, iid) == {"attempts": n, "status": "failing"}
    record_failures(1, STAGE_EXTRACT, [iid], "boom final")  # MAX-ésimo → 'review'
    assert _row(STAGE_EXTRACT, iid) == {"attempts": MAX_WORK_ATTEMPTS, "status": "review"}


def test_list_review_and_requeue() -> None:
    iid = _seed_inbox(_new_source(), "m1")
    for _ in range(MAX_WORK_ATTEMPTS):
        record_failures(1, STAGE_EXTRACT, [iid], "veneno")

    items = list_review(1, STAGE_EXTRACT)
    assert [it["inbox_id"] for it in items] == [iid]
    assert items[0]["attempts"] == MAX_WORK_ATTEMPTS

    assert requeue(1, STAGE_EXTRACT, iid) is True  # borra la fila → vuelve al work-set
    assert _row(STAGE_EXTRACT, iid) is None
    assert list_review(1, STAGE_EXTRACT) == []
    assert requeue(1, STAGE_EXTRACT, iid) is False  # ya no estaba


def test_stages_are_independent() -> None:
    iid = _seed_inbox(_new_source(), "m1")
    for _ in range(MAX_WORK_ATTEMPTS):
        record_failures(1, STAGE_EXTRACT, [iid], "x")
    # mismo inbox, OTRA etapa → contador propio (no lo arrastra el de extract).
    assert _row(STAGE_SUMMARIZE, iid) is None
    record_failures(1, STAGE_SUMMARIZE, [iid], "y")
    assert _row(STAGE_SUMMARIZE, iid) == {"attempts": 1, "status": "failing"}
    extract_row = _row(STAGE_EXTRACT, iid)
    assert extract_row is not None and extract_row["status"] == "review"


def test_window_bumps_every_message() -> None:
    """Un fallo de ventana suma a CADA mensaje (por inbox_id; daño colateral del veneno)."""
    sid = _new_source()
    i1 = _seed_inbox(sid, "m1")
    i2 = _seed_inbox(sid, "m2")
    record_failures(1, STAGE_EXTRACT, [i1, i2], "ventana falló")
    assert _row(STAGE_EXTRACT, i1) == {"attempts": 1, "status": "failing"}
    assert _row(STAGE_EXTRACT, i2) == {"attempts": 1, "status": "failing"}


def test_clear_failures_removes_only_the_recovered_messages() -> None:
    """Una ventana que sale bien limpia las fallas previas de SUS mensajes (y solo de esa etapa):
    la falla describe un intento, no al mensaje. Antes quedaba para siempre aunque el mensaje se
    re-extrajera con éxito."""
    sid = _new_source("dl-clear")
    a, b = _seed_inbox(sid, "a"), _seed_inbox(sid, "b")
    record_failures(1, STAGE_EXTRACT, [a, b], "llm error 400")
    record_failures(1, STAGE_SUMMARIZE, [a], "otra etapa")

    assert clear_failures(1, STAGE_EXTRACT, [a]) == 1
    assert clear_failures(1, STAGE_EXTRACT, []) == 0
    with connection() as c:
        rows = c.execute(
            text(
                "SELECT stage, inbox_id FROM work_item_failures WHERE user_id = 1 "
                "AND inbox_id IN (:a, :b) ORDER BY stage, inbox_id"
            ),
            {"a": a, "b": b},
        ).all()
    assert [(r[0], r[1]) for r in rows] == [(STAGE_EXTRACT, b), (STAGE_SUMMARIZE, a)]


def test_a_verdict_clears_the_relevance_failure() -> None:
    """Con veredicto la etapa quedó hecha: la falla anterior del juez se borra en la misma
    transacción (antes quedaba «failing» para siempre aunque el mensaje ya estuviera juzgado)."""
    sid = _new_source("dl-verdict")
    a, b = _seed_inbox(sid, "a"), _seed_inbox(sid, "b")
    record_failures(1, STAGE_RELEVANCE, [a, b], "el juez falló")
    with connection() as c:
        insert_verdicts(c, 1, [VerdictItem(inbox_id=a, verdict="relevant", method="llm")])
    assert _row(STAGE_RELEVANCE, a) is None
    assert _row(STAGE_RELEVANCE, b) == {"attempts": 1, "status": "failing"}


def test_sweep_removes_failures_of_stages_already_done() -> None:
    """Fallas viejas de mensajes que se procesaron por otro camino: relevancia con veredicto, y
    extracción con una extracción POSTERIOR a la falla. Lo que sigue sin hacer se queda."""
    sid = _new_source("dl-sweep")
    judged, extracted, pending, older = (_seed_inbox(sid, x) for x in ("j", "e", "p", "o"))
    record_failures(1, STAGE_RELEVANCE, [judged], "el juez falló")
    record_failures(1, STAGE_EXTRACT, [extracted, pending, older], "ventana falló")
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO relevance_verdicts (user_id, inbox_id, verdict, method) "
                "VALUES (1, :i, 'not_relevant', 'rule')"
            ),
            {"i": judged},
        )
        c.execute(
            text(
                "INSERT INTO module_extractions (user_id, module_slug, inbox_id, created_at) "
                "VALUES (1, 'finance', :new, NOW() + interval '1 minute'), "
                "       (1, 'finance', :old, NOW() - interval '1 day')"
            ),
            {"new": extracted, "old": older},
        )
        assert sweep_resolved(c, 1) == 2
    assert _row(STAGE_RELEVANCE, judged) is None and _row(STAGE_EXTRACT, extracted) is None
    # Sin extracción, o con una ANTERIOR a la falla (la falla es de un intento posterior): queda.
    assert _row(STAGE_EXTRACT, pending) is not None and _row(STAGE_EXTRACT, older) is not None
