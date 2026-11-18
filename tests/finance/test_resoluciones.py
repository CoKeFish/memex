"""«Ya lo pagué» / «no aplica» sobre un cobro que no se movió, sin contar la plata dos veces.

Finanzas guardaba el aviso de «falló» o «pendiente» y nada lo cerraba salvo un recibo emparejable:
un cobro que el dueño pagó por otro lado quedaba abierto para siempre, y la factura más el intento
fallido del mismo cobro salían como dos deudas.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.modules.finance import manual
from memex.modules.finance.consolidate import run_consolidation


def _at(day: int, month: int = 9) -> datetime:
    return datetime(2026, month, day, 12, 0, tzinfo=UTC)


def _row(conn: Any, *, who: str, amount: float, at: datetime, status: str, cur: str = "USD") -> int:
    """Una cruda + su consolidado + el link (lo que deja el pipeline real)."""
    tid = conn.execute(
        text(
            "INSERT INTO mod_finance_transactions (user_id, source_inbox_ids, direction, status, "
            "amount, currency, counterparty, occurred_at, occurred_at_precision, "
            "processing_outcome, processed_at) "
            "VALUES (1, ARRAY[]::bigint[], 'egreso', :st, :amt, :cur, :who, :at, 'datetime', "
            "'unique', NOW()) RETURNING id"
        ),
        {"st": status, "amt": amount, "cur": cur, "who": who, "at": at},
    ).scalar_one()
    cid = conn.execute(
        text(
            "INSERT INTO mod_finance_consolidated (user_id, direction, status, kind, amount, "
            "currency, counterparty, occurred_at, occurred_at_precision, winner_transaction_id) "
            "VALUES (1, 'egreso', :st, 'pago', :amt, :cur, :who, :at, 'datetime', :w) "
            "RETURNING id"
        ),
        {"st": status, "amt": amount, "cur": cur, "who": who, "at": at, "w": tid},
    ).scalar_one()
    conn.execute(
        text(
            "INSERT INTO mod_finance_transaction_links (user_id, consolidated_id, transaction_id) "
            "VALUES (1, :c, :t)"
        ),
        {"c": cid, "t": tid},
    )
    return int(cid)


def _state(conn: Any, cid: int) -> tuple[str, str | None, int | None]:
    r = conn.execute(
        text(
            "SELECT status, resolution, settled_by_id FROM mod_finance_consolidated WHERE id = :i"
        ),
        {"i": cid},
    ).one()
    return str(r[0]), r[1], r[2]


def _pending_ids(conn: Any) -> list[int]:
    return [int(r["id"]) for r in manual.pending_payments(conn, 1, resolve_days=30)]


def test_invoice_and_failed_attempt_of_the_same_charge_are_one_row() -> None:
    with connection() as conn:
        invoice = _row(conn, who="Nubix", amount=40, at=_at(30), status="pendiente")
        failed = _row(conn, who="Nubix", amount=40, at=_at(1, 10), status="fallida")
        other = _row(conn, who="Nubix", amount=25.10, at=_at(5), status="fallida")
        rows = manual.pending_payments(conn, 1, resolve_days=30)
        assert [r["id"] for r in rows] == [failed, other]  # la factura se plegó en el intento
        assert rows[0]["twin_ids"] == [invoice] and rows[0]["status"] == "fallida"
        assert rows[1]["twin_ids"] == []


def test_paid_counts_as_an_expense_and_leaves_the_list() -> None:
    with connection() as conn:
        failed = _row(conn, who="Nubix", amount=25.10, at=_at(5), status="fallida")
        out = manual.resolve_pending(conn, 1, failed, "pagado")
        assert out["counts_as_expense"] is True and out["settled_by_id"] is None
        assert _state(conn, failed) == ("completada", "pagado", None)
        assert _pending_ids(conn) == []


def test_paid_does_not_count_twice_when_the_real_payment_is_already_there() -> None:
    with connection() as conn:
        failed = _row(conn, who="Tren", amount=39.62, at=_at(18, 8), status="fallida")
        real = _row(conn, who="Tren", amount=39.62, at=_at(21, 8), status="completada")
        out = manual.resolve_pending(conn, 1, failed, "pagado")
        assert out["counts_as_expense"] is False and out["settled_by_id"] == real
        assert _state(conn, failed) == ("fallida", "pagado", real)  # cerrada, sin sumar


def test_paid_closes_the_twin_without_counting_it() -> None:
    with connection() as conn:
        invoice = _row(conn, who="Nubix", amount=40, at=_at(30), status="pendiente")
        failed = _row(conn, who="Nubix", amount=40, at=_at(1, 10), status="fallida")
        out = manual.resolve_pending(conn, 1, failed, "pagado")
        assert out["twin_ids"] == [invoice]
        assert _state(conn, failed) == ("completada", "pagado", None)  # la que cuenta
        assert _state(conn, invoice) == ("pendiente", "pagado", failed)  # apunta a ella
        assert _pending_ids(conn) == []
        total = conn.execute(
            text(
                "SELECT COALESCE(sum(amount), 0) FROM mod_finance_consolidated "
                "WHERE status = 'completada'"
            )
        ).scalar_one()
        assert float(total) == 40.0  # una sola vez


def test_dismissed_leaves_the_list_and_never_counts() -> None:
    with connection() as conn:
        contract = _row(conn, who="Operador", amount=53900, at=_at(3, 10), status="pendiente")
        out = manual.resolve_pending(conn, 1, contract, "descartado")
        assert out["counts_as_expense"] is False
        assert _state(conn, contract) == ("pendiente", "descartado", None)
        assert _pending_ids(conn) == []


def test_undo_restores_what_the_messages_say() -> None:
    with connection() as conn:
        invoice = _row(conn, who="Nubix", amount=40, at=_at(30), status="pendiente")
        failed = _row(conn, who="Nubix", amount=40, at=_at(1, 10), status="fallida")
        manual.resolve_pending(conn, 1, failed, "pagado")
        assert manual.unresolve_pending(conn, 1, failed) is True
        assert _state(conn, failed) == ("fallida", None, None)
        assert _state(conn, invoice) == ("pendiente", None, None)  # la gemela vuelve con ella
        assert _pending_ids(conn) == [failed]
        assert manual.unresolve_pending(conn, 1, failed) is False  # nada que deshacer


def test_resolution_survives_reconsolidation() -> None:
    """Reconstruir la proyección no le devuelve el «falló» a lo que el dueño ya dio por pagado."""
    with connection() as conn:
        failed = _row(conn, who="Nubix", amount=25.10, at=_at(5), status="fallida")
        manual.resolve_pending(conn, 1, failed, "pagado")
    run_consolidation(1)
    with connection() as conn:
        assert _state(conn, failed) == ("completada", "pagado", None)


def test_receipt_arriving_later_stops_the_double_count() -> None:
    """El dueño dijo «ya lo pagué» y después llegó el recibo: quedan dos filas con la misma plata.
    La reconciliación le apunta el pago real a la que marcó el dueño, que deja de sumar."""
    with connection() as conn:
        failed = _row(conn, who="Nubix", amount=25.10, at=_at(5), status="fallida")
        manual.resolve_pending(conn, 1, failed, "pagado")
        assert manual.reconcile_resolutions(conn, 1) == 0  # todavía no hay recibo
        real = _row(conn, who="Nubix", amount=25.10, at=_at(7), status="completada")
        assert manual.reconcile_resolutions(conn, 1) == 1
        assert _state(conn, failed) == ("fallida", "pagado", real)
        assert manual.reconcile_resolutions(conn, 1) == 0  # idempotente


def test_resolve_rejects_what_makes_no_sense() -> None:
    with connection() as conn:
        paid = _row(conn, who="Café", amount=5, at=_at(2), status="completada")
        with pytest.raises(ValueError, match="ya figura como pagado"):
            manual.resolve_pending(conn, 1, paid, "pagado")
        with pytest.raises(ValueError, match="no existe"):
            manual.resolve_pending(conn, 1, 999_999, "pagado")
        with pytest.raises(ValueError, match="resolución inválida"):
            manual.resolve_pending(conn, 1, paid, "quizás")


def _con_origen(conn: Any, cid: int, inbox_ids: list[int]) -> None:
    conn.execute(
        text(
            "UPDATE mod_finance_transactions SET source_inbox_ids = :ids WHERE id = "
            "(SELECT winner_transaction_id FROM mod_finance_consolidated WHERE id = :c)"
        ),
        {"ids": inbox_ids, "c": cid},
    )


def _evento(conn: Any, inbox_ids: list[int], status: str | None, kind: str | None) -> None:
    conn.execute(
        text(
            "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, starts_on, origin, "
            "provider_status, metadata) VALUES (1, :ids, 'Alojamiento', '2026-10-31', "
            "'extraction', :s, CAST(:m AS jsonb))"
        ),
        {"ids": inbox_ids, "s": status, "m": json.dumps({"cancelled_kind": kind} if kind else {})},
    )


def test_cobro_de_una_reserva_cancelada_sale_de_por_resolver() -> None:
    # 2026-10-20: «Booking cancelled» canceló la estadía en el calendario, pero el cobro pendiente
    # de esa reserva seguía en «pagos por resolver».
    with connection() as conn:
        cancelada = _row(
            conn, who="Hostal A", amount=28.5, at=_at(15, 10), status="pendiente", cur="EUR"
        )
        movida = _row(
            conn, who="Hostal B", amount=30, at=_at(15, 10), status="pendiente", cur="EUR"
        )
        viva = _row(conn, who="Hostal C", amount=31, at=_at(15, 10), status="pendiente", cur="EUR")
        _con_origen(conn, cancelada, [9_910_001])
        _con_origen(conn, movida, [9_910_002])
        _con_origen(conn, viva, [9_910_003])
        _evento(conn, [9_910_001], "cancelled", "cancelado")
        _evento(conn, [9_910_002], "cancelled", "reprogramado")  # sigue viva con otra fecha
        _evento(conn, [9_910_003], "cancelled", "cancelado")
        _evento(conn, [9_910_003], None, None)  # el mismo correo dejó otro evento vivo
        pendientes = _pending_ids(conn)
        assert cancelada not in pendientes
        assert movida in pendientes and viva in pendientes


def test_mismo_comercio_ignora_forma_juridica_y_mayusculas() -> None:
    assert manual.mismo_comercio("VELOZ", "Veloz SE")
    assert manual.mismo_comercio("Domilo S.A.S.", "domilo")
    assert manual.mismo_comercio("Veloz", "Veloz Bus")
    assert not manual.mismo_comercio("La", "La Rebaja")  # una palabra corta no alcanza
    assert not manual.mismo_comercio("Claro", "Movistar")


def test_cobro_saldado_por_un_pago_con_otro_nombre_sale_de_por_resolver() -> None:
    # 2026-10-20: «Please confirm your payment of €22.48 to VELOZ» y después el recibo de «Veloz SE»
    # por lo mismo; el cobro seguía pendiente porque el nombre no era idéntico.
    with connection() as conn:
        cobro = _row(conn, who="VELOZ", amount=22.48, at=_at(14, 10), status="pendiente", cur="EUR")
        _row(conn, who="Veloz SE", amount=22.48, at=_at(15, 10), status="completada", cur="EUR")
        otro = _row(conn, who="VELOZ", amount=40, at=_at(14, 10), status="pendiente", cur="EUR")
        pendientes = _pending_ids(conn)
        assert cobro not in pendientes and otro in pendientes
