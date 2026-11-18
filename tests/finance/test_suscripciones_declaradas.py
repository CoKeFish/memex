"""Suscripciones que nacen de lo que un recibo DECLARA, y su administración a mano.

El caso de origen (2026-10-01): el recibo de una tienda de aplicaciones decía «plan mensual, se
renueva el 1 de noviembre» y cobraba una razón social; finanzas guardó el cargo pero no lo trató
como suscripción (hacían falta dos cobros con ritmo) ni lo mostraba con el nombre de la app. Los
nombres de acá son inventados: lo que se prueba es la forma del caso.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.modules.finance import subscriptions as subs
from memex.modules.finance.schema import TransactionItem, normalize_billing_period


def _charge(
    conn: Any,
    *,
    who: str,
    amount: float,
    on: date,
    currency: str = "COP",
    status: str = "completada",
    product: str = "",
    period: str = "",
    renews_on: date | None = None,
    category: str = "software",
) -> int:
    """Un cargo consolidado con su cruda enlazada; lo declarado va en el `metadata` de la cruda,
    que es donde lo deja el extractor."""
    meta: dict[str, str] = {}
    if product:
        meta["product"] = product
    if period:
        meta["billing_period"] = period
    if renews_on is not None:
        meta["renews_on"] = renews_on.isoformat()
    tid = conn.execute(
        text(
            """
            INSERT INTO mod_finance_transactions
              (user_id, source_inbox_ids, direction, status, amount, currency, counterparty,
               occurred_at, metadata)
            VALUES (1, ARRAY[]::bigint[], 'egreso', :st, :amt, :cur, :who, :on,
                    CAST(:meta AS JSONB))
            RETURNING id
            """
        ),
        {
            "st": status,
            "amt": amount,
            "cur": currency,
            "who": who,
            "on": on,
            "meta": json.dumps(meta),
        },
    ).scalar_one()
    cid = conn.execute(
        text(
            """
            INSERT INTO mod_finance_consolidated
              (user_id, direction, amount, currency, category, counterparty, occurred_at,
               occurred_at_precision, status, kind, winner_transaction_id)
            VALUES (1, 'egreso', :amt, :cur, :cat, :who, :on, 'date', :st, 'pago', :w)
            RETURNING id
            """
        ),
        {
            "amt": amount,
            "cur": currency,
            "cat": category,
            "who": who,
            "on": on,
            "st": status,
            "w": tid,
        },
    ).scalar_one()
    conn.execute(
        text(
            "INSERT INTO mod_finance_transaction_links (user_id, consolidated_id, transaction_id) "
            "VALUES (1, :c, :t)"
        ),
        {"c": cid, "t": tid},
    )
    return int(cid)


# --- lo que el extractor acepta ---------------------------------------------------------------- #


def test_schema_normalizes_what_the_receipt_declares() -> None:
    item = TransactionItem(
        source_inbox_ids=(1,),
        amount="59000",
        currency="cop",
        counterparty="Idiomas Globales Ltd.",
        product="  Lingua — Plan Premium ",
        billing_period="Mensual",
        renews_on="2026-11-01",
    )
    assert item.product == "Lingua — Plan Premium"
    assert item.billing_period == "monthly"
    assert item.renews_on == date(2026, 11, 1)


def test_schema_never_drops_the_charge_over_a_bad_declaration() -> None:
    """Lo declarado es un extra: un periodo raro o una fecha ilegible no invalidan el cobro."""
    item = TransactionItem(
        source_inbox_ids=(1,),
        amount="10",
        currency="USD",
        billing_period="cada tanto",
        renews_on="pronto",
    )
    assert item.billing_period == "" and item.renews_on is None and item.product == ""
    assert normalize_billing_period("anual") == "yearly"
    assert normalize_billing_period(None) == ""


# --- nace del primer recibo -------------------------------------------------------------------- #


def test_a_single_receipt_that_declares_it_is_already_a_subscription() -> None:
    with connection() as conn:
        _charge(
            conn,
            who="Idiomas Globales Ltd.",
            amount=59000,
            on=date(2026, 10, 1),
            product="Lingua — Plan Premium",
            period="monthly",
            renews_on=date(2026, 11, 1),
        )
        stats = subs.detect(conn, 1, today=date(2026, 10, 1))
        assert stats.declared == 1 and stats.created == 1

        (sub,) = subs.list_subscriptions(conn, 1)
        assert sub["source"] == "declarada" and sub["status"] == "activa"
        assert sub["name"] == "Lingua — Plan Premium"  # como la conoce el dueño
        assert sub["provider"] == "Idiomas Globales Ltd."  # quien cobra
        assert sub["amount_typical"] == 59000 and sub["charges"] == 1
        assert sub["period"] == "monthly" and sub["next_renewal_on"] == date(2026, 11, 1)
        assert subs.monthly_commitment(conn, 1)[0]["monthly"] == 59000

        # Idempotente: releer no la duplica.
        again = subs.detect(conn, 1, today=date(2026, 10, 2))
        assert again.created == 0 and len(subs.list_subscriptions(conn, 1)) == 1


def test_without_a_declaration_one_charge_is_still_not_a_subscription() -> None:
    with connection() as conn:
        _charge(conn, who="Tienda", amount=59000, on=date(2026, 10, 1), product="Algo")
        assert subs.detect(conn, 1, today=date(2026, 10, 1)).detected == 0


def test_a_declared_membership_does_not_drag_the_other_purchases() -> None:
    """Una membresía declarada entre muchas compras al mismo proveedor: la suscripción es solo la
    membresía (su monto, sus cobros), no el promedio de todo lo que se le compró."""
    with connection() as conn:
        for day, amount in ((3, 12000), (9, 18500), (14, 9000), (21, 15000), (27, 22000)):
            _charge(conn, who="Viajes Ya", amount=amount, on=date(2026, 9, day))
        _charge(
            conn,
            who="Viajes Ya",
            amount=19900,
            on=date(2026, 9, 5),
            product="Viajes Ya Plus",
            period="monthly",
        )
        subs.detect(conn, 1, today=date(2026, 9, 28))
        (sub,) = subs.list_subscriptions(conn, 1)
        assert sub["name"] == "Viajes Ya Plus" and sub["amount_typical"] == 19900
        assert sub["charges"] == 1
        # El día de cobro sale del único cobro: el 5.
        assert sub["next_renewal_on"] == date(2026, 10, 5)


def test_a_contract_without_a_charge_yet_is_a_subscription() -> None:
    """Alta de un plan: todavía no hay cobro (va `pendiente`), pero el compromiso ya existe."""
    with connection() as conn:
        _charge(
            conn,
            who="Operador Móvil",
            amount=53900,
            on=date(2026, 9, 24),
            status="pendiente",
            period="monthly",
        )
        subs.detect(conn, 1, today=date(2026, 10, 1))
        (sub,) = subs.list_subscriptions(conn, 1)
        assert sub["source"] == "declarada" and sub["charges"] == 0
        assert sub["amount_typical"] == 53900 and sub["last_charge_on"] is None
        assert sub["next_renewal_on"] == date(2026, 10, 24)


def test_declared_goes_stale_when_charges_stop() -> None:
    with connection() as conn:
        _charge(
            conn, who="App", amount=10, on=date(2026, 3, 1), product="App Pro", period="monthly"
        )
        subs.detect(conn, 1, today=date(2026, 9, 12))
        assert subs.list_subscriptions(conn, 1)[0]["status"] == "sin_cobros"


# --- lo que NO es una suscripción, y los restos viejos ------------------------------------------ #


def test_a_habit_with_rhythm_is_not_a_subscription() -> None:
    """Con los extractos del banco cargados, el restaurante de siempre y la transferencia a una
    persona también caen «el mismo día cada mes». El ritmo solo no alcanza: tiene que ser un rubro
    donde cobrar cada periodo es lo normal."""
    with connection() as conn:
        for m in (3, 4, 5, 6):
            _charge(conn, who="Restaurante", amount=80000, on=date(2026, m, 26), category="comida")
            _charge(conn, who="Juan", amount=50000, on=date(2026, m, 5), category="transferencia")
            _charge(
                conn,
                who="Series TV",
                amount=18900,
                on=date(2026, m, 21),
                category="entretenimiento",
            )
        stats = subs.detect(conn, 1, today=date(2026, 6, 28))
        assert [s["provider"] for s in subs.list_subscriptions(conn, 1)] == ["Series TV"]
        assert stats.detected == 1


def test_a_declared_one_is_kept_whatever_its_category() -> None:
    """Si el recibo lo declara, alguien ya dijo que se repite: el rubro no lo veta."""
    with connection() as conn:
        _charge(
            conn,
            who="Club de vinos",
            amount=90000,
            on=date(2026, 9, 10),
            period="monthly",
            category="comida",
        )
        subs.detect(conn, 1, today=date(2026, 9, 12))
        assert [s["provider"] for s in subs.list_subscriptions(conn, 1)] == ["Club de vinos"]


def test_proposals_the_detector_no_longer_sees_are_removed() -> None:
    """Los cargos cambiaron (se deduplicaron, se re-leyeron con otro nombre): la propuesta vieja
    no queda duplicando a la nueva. Lo que el dueño tocó no se borra."""
    with connection() as conn:
        old = [_charge(conn, who="Nube Vieja", amount=10, on=date(2026, m, 1)) for m in (3, 4, 5)]
        kept = [_charge(conn, who="Fijada", amount=7, on=date(2026, m, 9)) for m in (3, 4, 5)]
        subs.detect(conn, 1, today=date(2026, 5, 20))
        fijada = next(s for s in subs.list_subscriptions(conn, 1) if s["provider"] == "Fijada")
        subs.update_subscription(conn, 1, fijada["id"], name="Mi fijada")

        # Los cargos de las dos desaparecen del historial (como al fundirse en otro consolidado).
        conn.execute(
            text("UPDATE mod_finance_consolidated SET deleted = TRUE WHERE id = ANY(:ids)"),
            {"ids": old + kept},
        )
        stats = subs.detect(conn, 1, today=date(2026, 5, 21))
        assert stats.removed == 1
        assert [s["name"] for s in subs.list_subscriptions(conn, 1)] == ["Mi fijada"]


# --- el dueño administra ----------------------------------------------------------------------- #


def test_manual_subscription_and_edit() -> None:
    with connection() as conn:
        row = subs.create_manual(
            conn,
            1,
            name="Gimnasio",
            amount=120000,
            currency="cop",
            period="monthly",
            next_renewal_on=date(2026, 10, 15),
        )
        assert row["source"] == "manual" and row["pinned"] is True
        assert row["name"] == "Gimnasio" and row["currency"] == "COP"
        assert "día 15" in row["cadence_human"]

        with pytest.raises(ValueError, match="ya hay una suscripción"):
            subs.create_manual(
                conn,
                1,
                name="gimnasio",
                amount=1,
                currency="COP",
                period="monthly",
                next_renewal_on=date(2026, 10, 15),
            )

        edited = subs.update_subscription(
            conn, 1, row["id"], amount=135000, period="yearly", next_renewal_on=date(2027, 1, 10)
        )
        assert edited is not None
        assert edited["amount_typical"] == 135000 and edited["period"] == "yearly"
        assert edited["next_renewal_on"] == date(2027, 1, 10)

        assert subs.update_subscription(conn, 1, 999_999, amount=1) is None
        with pytest.raises(ValueError, match="mayor que cero"):
            subs.update_subscription(conn, 1, row["id"], amount=0)


def test_manual_subscription_gets_its_charges_and_keeps_what_the_owner_set() -> None:
    """Fijada: el detector le cuelga los cobros que vea y corre la renovación, pero no le pisa el
    nombre ni el monto que puso el dueño."""
    with connection() as conn:
        row = subs.create_manual(
            conn,
            1,
            name="Mi nube",
            provider="Nubix",
            amount=30,
            currency="USD",
            period="monthly",
            next_renewal_on=date(2026, 7, 1),
        )
        for m in (4, 5, 6, 7):
            _charge(conn, who="Nubix", amount=25, on=date(2026, m, 1), currency="USD")
        stats = subs.detect(conn, 1, today=date(2026, 7, 10))
        assert stats.refreshed == 1 and stats.created == 0

        sub = subs.get_subscription(conn, 1, row["id"])
        assert sub is not None
        assert sub["name"] == "Mi nube" and sub["amount_typical"] == 30  # lo del dueño, intacto
        assert sub["charges"] == 4 and sub["last_charge_on"] == date(2026, 7, 1)
        assert sub["next_renewal_on"] == date(2026, 8, 1)  # ya se cobró julio: toca agosto


def test_cancelled_is_not_proposed_again() -> None:
    with connection() as conn:
        _charge(
            conn, who="App", amount=10, on=date(2026, 9, 1), product="App Pro", period="monthly"
        )
        subs.detect(conn, 1, today=date(2026, 9, 2))
        sub_id = subs.list_subscriptions(conn, 1)[0]["id"]
        assert subs.update_subscription(conn, 1, sub_id, status="cancelada") is not None

        _charge(
            conn, who="App", amount=10, on=date(2026, 10, 1), product="App Pro", period="monthly"
        )
        stats = subs.detect(conn, 1, today=date(2026, 10, 2))
        assert stats.skipped_user_owned == 1 and stats.created == 0
        assert subs.list_subscriptions(conn, 1) == []
        assert subs.get_subscription(conn, 1, sub_id)["status"] == "cancelada"  # type: ignore[index]


def test_renewal_never_stays_in_the_past() -> None:
    """Una cargada a mano sin cobros vistos: pasada la fecha, se corre a la siguiente."""
    with connection() as conn:
        row = subs.create_manual(
            conn,
            1,
            name="Arriendo del local",
            amount=500000,
            currency="COP",
            period="monthly",
            next_renewal_on=date(2026, 9, 5),
        )
        subs.detect(conn, 1, today=date(2026, 10, 1))
        sub = subs.get_subscription(conn, 1, row["id"])
        assert sub is not None and sub["next_renewal_on"] == date(2026, 10, 5)


def test_period_of_reads_back_the_rule() -> None:
    for period in ("weekly", "biweekly", "monthly", "yearly"):
        cadence = subs.declared_cadence(period, date(2026, 10, 1))
        assert subs.period_of(cadence.recurrence) == period
    assert subs.period_of(()) == ""
    with pytest.raises(ValueError, match="periodo inválido"):
        subs.declared_cadence("diario", date(2026, 10, 1))
