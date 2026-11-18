"""Política de recordatorio por elemento («cada N días» / «no antes de») y cómo la respetan el
resumen matutino y el aviso de pagos. Pedido del dueño (2026-09-28): «falta algo para silenciar,
por ejemplo lo de la condonación… quizás agregar la frecuencia con la que recuerda»."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.modules.asuntos import store as asuntos_store
from memex.modules.tareas.module import add as add_tarea
from memex.notifications import recordatorios as rec
from memex.notifications.producers import ProducerContext, pagos, resumen

TZ = ZoneInfo("America/Bogota")
TODAY = date(2026, 9, 10)


def _ctx(conn: Any, now: datetime, spec: Any, **overrides: Any) -> ProducerContext:
    return ProducerContext(conn, 1, now, {**spec.default_config, **overrides})


def _at(day: date, hh: int = 7) -> datetime:
    return datetime.combine(day, time(hh, 0), tzinfo=TZ)


def _resumen(now: datetime) -> str:
    with connection() as c:
        (d,) = asyncio.run(resumen.produce(_ctx(c, now, resumen.SPEC)))
    return str(d.body)


def test_toca_cada_n_dias_y_desde() -> None:
    p = rec.Politica("asunto", 1, cada_dias=7, desde=None, nota="", set_on=TODAY)
    assert not p.toca(TODAY, default=True)  # el día que lo fijó ya lo sabe
    assert p.toca(TODAY + timedelta(days=7), default=False)
    assert not p.toca(TODAY + timedelta(days=8), default=True)
    q = rec.Politica(
        "asunto", 1, cada_dias=None, desde=TODAY + timedelta(days=5), nota="", set_on=TODAY
    )
    assert not q.toca(TODAY + timedelta(days=4), default=True)
    assert q.toca(TODAY + timedelta(days=5), default=True)
    assert not q.toca(TODAY + timedelta(days=5), default=False)  # después, la regla general
    r = rec.Politica(
        "pago", 1, cada_dias=30, desde=TODAY + timedelta(days=10), nota="", set_on=TODAY
    )
    assert r.toca(TODAY + timedelta(days=10), default=False)
    assert not r.toca(TODAY + timedelta(days=20), default=True)
    assert r.toca(TODAY + timedelta(days=40), default=False)
    assert rec.toca(None, TODAY, default=True) and not rec.toca(None, TODAY, default=False)
    assert r.describe() == "cada 30 días desde el 20/09"
    assert q.describe() == "no antes del 15/09" and p.describe() == "cada 7 días"


def test_store_roundtrip(conn: Any) -> None:
    with pytest.raises(ValueError):
        rec.set_policy(conn, 1, "asunto", 5, cada_dias=None, desde=None)
    with pytest.raises(ValueError):
        rec.set_policy(conn, 1, "cosa", 5, cada_dias=3, desde=None)
    p = rec.set_policy(conn, 1, "asunto", 5, cada_dias=30, desde=None, nota="espera", today=TODAY)
    assert p.set_on == TODAY and rec.get_policies(conn, 1, "asunto") == {5: p}
    assert rec.get_policies(conn, 1, "tarea") == {}
    p2 = rec.set_policy(conn, 1, "asunto", 5, cada_dias=None, desde=date(2026, 11, 1), today=TODAY)
    assert rec.get_policy(conn, 1, "asunto", 5) == p2 and p2.cada_dias is None
    assert rec.clear_policy(conn, 1, "asunto", 5) and not rec.clear_policy(conn, 1, "asunto", 5)
    assert rec.get_policy(conn, 1, "asunto", 5) is None
    assert rec.parse_desde(" 2026-11-01 ") == date(2026, 11, 1) and rec.parse_desde("") is None
    with pytest.raises(ValueError):
        rec.parse_desde("mañana")


def test_resumen_respeta_la_politica() -> None:
    """El asunto con novedad, su tarea vencida y un pago fallido salen hoy (día 7 de la cadencia);
    con «no antes del 1/10» sobre el asunto desaparecen él y su tarea (la suelta sigue), también
    del panorama del lunes; con «cada 7 días» fijado hace 7, hoy toca y mañana no."""
    with connection() as c:
        cond = asuntos_store.create_asunto(
            c, 1, name="Condonación FONDEX", kind="tramite", status="abierto", priority="alta"
        )
        asuntos_store.record_state(c, 1, cond, "FONDEX pidió el certificado", closed=False)
        add_tarea(c, 1, title="Vencida del asunto", due_on=TODAY - timedelta(days=7), asunto=cond)
        add_tarea(c, 1, title="Suelta vencida", due_on=TODAY - timedelta(days=7))
        pago = int(
            c.execute(
                text(
                    "INSERT INTO mod_finance_consolidated (user_id, direction, status, kind, "
                    "amount, currency, category, counterparty, place, occurred_at, "
                    "occurred_at_precision, description) VALUES (1, 'egreso', 'fallida', 'pago', "
                    "100, 'USD', 'software', 'Nubix', '', :o, 'datetime', '') RETURNING id"
                ),
                # edad medida contra la fecha REAL (CURRENT_DATE), no contra TODAY del test
                {"o": datetime.now(TZ) - timedelta(days=7)},
            ).scalar_one()
        )
    body = _resumen(_at(TODAY))
    assert "novedad: FONDEX" in body and "Vencida del asunto" in body and "Nubix" in body

    with connection() as c:
        rec.set_policy(c, 1, "asunto", cond, cada_dias=None, desde=date(2026, 10, 1), today=TODAY)
        rec.set_policy(c, 1, "pago", pago, cada_dias=None, desde=date(2026, 10, 1), today=TODAY)
    body = _resumen(_at(TODAY))
    assert "Condonación" not in body and "Vencida del asunto" not in body
    assert "Suelta vencida" in body and "Nubix" not in body
    lunes = _resumen(_at(date(2026, 9, 14)))  # panorama semanal
    assert "Condonación" not in lunes and "Vencida del asunto" not in lunes
    assert "Suelta vencida" in lunes
    # llegó la fecha: vuelve la regla general (la novedad se mide contra la fecha del resumen)
    with connection() as c:
        c.execute(
            text("UPDATE mod_asuntos SET state_updated_at = :t WHERE id = :a"),
            {"t": _at(date(2026, 10, 1), 6), "a": cond},
        )
    body = _resumen(_at(date(2026, 10, 1)))
    assert "Condonación FONDEX [alta] · novedad" in body and "Nubix" in body

    with connection() as c:
        rec.set_policy(
            c,
            1,
            "asunto",
            cond,
            cada_dias=7,
            desde=None,
            nota="espera a FONDEX",
            today=TODAY - timedelta(days=7),
        )
    body = _resumen(_at(TODAY))
    assert "Condonación FONDEX [alta] · novedad" in body and "Vencida del asunto" in body
    assert "Condonación" not in _resumen(_at(TODAY + timedelta(days=1)))
    # sin novedad ni plazo, el día que toca lo trae la política misma (con la nota)
    with connection() as c:
        c.execute(
            text("UPDATE mod_asuntos SET state_updated_at = :t WHERE id = :a"),
            {"t": _at(TODAY - timedelta(days=3)), "a": cond},
        )
    body = _resumen(_at(TODAY))
    assert "Condonación FONDEX [alta] · recordatorio cada 7 días · espera a FONDEX" in body
    # un plazo concreto se avisa aunque la política diga que hoy no
    with connection() as c:
        c.execute(
            text("UPDATE mod_asuntos SET due_on = :d WHERE id = :a"),
            {"d": TODAY + timedelta(days=2), "a": cond},
        )
    body = _resumen(_at(TODAY + timedelta(days=1)))
    assert "Condonación FONDEX [alta] · vence 12/09" in body


def test_aviso_de_pago_respeta_desde() -> None:
    with connection() as c:
        pago = int(
            c.execute(
                text(
                    "INSERT INTO mod_finance_consolidated (user_id, direction, status, kind, "
                    "amount, currency, category, counterparty, place, occurred_at, "
                    "occurred_at_precision, description) VALUES (1, 'egreso', 'fallida', 'pago', "
                    "100, 'USD', 'software', 'Nubix', '', :o, 'datetime', '') RETURNING id"
                ),
                {"o": datetime.now(TZ) - timedelta(days=2)},
            ).scalar_one()
        )
    with connection() as c:
        assert len(asyncio.run(pagos.produce(_ctx(c, _at(TODAY, 9), pagos.SPEC)))) == 1
        rec.set_policy(c, 1, "pago", pago, cada_dias=None, desde=date(2026, 10, 1), today=TODAY)
        assert asyncio.run(pagos.produce(_ctx(c, _at(TODAY, 9), pagos.SPEC))) == []
        assert len(asyncio.run(pagos.produce(_ctx(c, _at(date(2026, 10, 1), 9), pagos.SPEC)))) == 1


def test_api_pago_recordatorio(client: Any) -> None:
    with connection() as c:
        pago = int(
            c.execute(
                text(
                    "INSERT INTO mod_finance_consolidated (user_id, direction, status, kind, "
                    "amount, currency, category, counterparty, place, occurred_at, "
                    "occurred_at_precision, description) VALUES (1, 'egreso', 'fallida', 'pago', "
                    "100, 'USD', 'software', 'Nubix', '', NOW(), 'datetime', '') RETURNING id"
                )
            ).scalar_one()
        )
    r = client.put(f"/finance/pending/{pago}/recordatorio", json={"cada_dias": 30})
    assert r.status_code == 200
    assert r.json()["kind"] == "pago" and r.json()["descripcion"] == "cada 30 días"
    assert client.put(f"/finance/pending/{pago}/recordatorio", json={}).status_code == 422
    assert (
        client.put("/finance/pending/999999/recordatorio", json={"cada_dias": 7}).status_code == 404
    )
    assert client.delete(f"/finance/pending/{pago}/recordatorio").status_code == 204
    with connection() as c:
        assert rec.get_policy(c, 1, "pago", pago) is None
