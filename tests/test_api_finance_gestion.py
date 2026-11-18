"""API de finanzas: resolver un cobro que no se movió y administrar suscripciones desde la página.

`PUT/DELETE /finance/pending/{id}/resolucion`, `POST /finance/subscriptions`,
`PATCH /finance/subscriptions/{id}`, y los campos nuevos de las listas (`product`, `resolution`,
`twin_ids`, `name`).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from memex.db import connection


def _cobro(
    *,
    who: str,
    amount: float,
    at: datetime,
    status: str = "completada",
    currency: str = "COP",
    meta: dict[str, str] | None = None,
    user_id: int = 1,
) -> int:
    with connection() as c:
        tid = c.execute(
            text(
                "INSERT INTO mod_finance_transactions (user_id, source_inbox_ids, direction, "
                "status, amount, currency, counterparty, occurred_at, metadata) "
                "VALUES (:u, ARRAY[]::bigint[], 'egreso', :st, :amt, :cur, :who, :at, "
                "CAST(:meta AS JSONB)) RETURNING id"
            ),
            {
                "u": user_id,
                "st": status,
                "amt": amount,
                "cur": currency,
                "who": who,
                "at": at,
                "meta": json.dumps(meta or {}),
            },
        ).scalar_one()
        cid = c.execute(
            text(
                "INSERT INTO mod_finance_consolidated (user_id, direction, status, kind, amount, "
                "currency, category, counterparty, occurred_at, occurred_at_precision, "
                "winner_transaction_id) VALUES (:u, 'egreso', :st, 'pago', :amt, :cur, "
                "'software', :who, :at, 'datetime', :w) RETURNING id"
            ),
            {
                "u": user_id,
                "st": status,
                "amt": amount,
                "cur": currency,
                "who": who,
                "at": at,
                "w": tid,
            },
        ).scalar_one()
        c.execute(
            text(
                "INSERT INTO mod_finance_transaction_links "
                "(user_id, consolidated_id, transaction_id) VALUES (:u, :c, :t)"
            ),
            {"u": user_id, "c": cid, "t": tid},
        )
    return int(cid)


_OCT1 = datetime(2026, 10, 1, 5, 26, tzinfo=UTC)


def test_transactions_expose_the_product_name(client: Any) -> None:
    _cobro(
        who="Idiomas Globales Ltd.",
        amount=59000,
        at=_OCT1,
        meta={"product": "Lingua — Plan Premium", "billing_period": "monthly"},
    )
    (item,) = client.get("/finance/transactions").json()["items"]
    assert item["counterparty"] == "Idiomas Globales Ltd."
    assert item["product"] == "Lingua — Plan Premium"
    assert item["resolution"] is None


def test_resolve_paid_then_undo(client: Any) -> None:
    factura = _cobro(
        who="Nubix",
        amount=40,
        at=datetime(2026, 9, 30, 12, tzinfo=UTC),
        status="pendiente",
        currency="USD",
    )
    fallo = _cobro(who="Nubix", amount=40, at=_OCT1, status="fallida", currency="USD")

    pend = client.get("/finance/pending?days=365").json()["items"]
    assert [p["id"] for p in pend] == [fallo]  # una sola fila por el mismo cobro
    assert pend[0]["twin_ids"] == [factura] and pend[0]["status"] == "fallida"

    r = client.put(f"/finance/pending/{fallo}/resolucion", json={"resolution": "pagado"})
    assert r.status_code == 200
    body = r.json()
    assert body["counts_as_expense"] is True and body["twin_ids"] == [factura]
    assert client.get("/finance/pending?days=365").json()["items"] == []

    filas = {i["id"]: i for i in client.get("/finance/transactions?status=all").json()["items"]}
    assert (filas[fallo]["status"], filas[fallo]["resolution"]) == ("completada", "pagado")
    assert filas[factura]["status"] == "pendiente"  # cerrada, no suma

    assert client.delete(f"/finance/pending/{fallo}/resolucion").status_code == 204
    assert [p["id"] for p in client.get("/finance/pending?days=365").json()["items"]] == [fallo]
    assert client.delete(f"/finance/pending/{fallo}/resolucion").status_code == 404


def test_resolve_dismiss_and_errors(client: Any, seed_user2: int) -> None:
    contrato = _cobro(who="Operador", amount=53900, at=_OCT1, status="pendiente")
    pagado = _cobro(who="Café", amount=5000, at=_OCT1)
    ajeno = _cobro(who="Otro", amount=1, at=_OCT1, status="fallida", user_id=seed_user2)

    r = client.put(f"/finance/pending/{contrato}/resolucion", json={"resolution": "descartado"})
    assert r.status_code == 200 and r.json()["counts_as_expense"] is False
    assert client.get("/finance/pending?days=365").json()["items"] == []

    assert (
        client.put(
            f"/finance/pending/{pagado}/resolucion", json={"resolution": "pagado"}
        ).status_code
        == 409
    )
    assert (
        client.put(
            f"/finance/pending/{ajeno}/resolucion", json={"resolution": "pagado"}
        ).status_code
        == 404
    )
    assert (
        client.put(f"/finance/pending/{contrato}/resolucion", json={"resolution": "x"}).status_code
        == 422
    )


def test_subscription_declared_by_a_receipt_shows_up_by_its_name(client: Any) -> None:
    """El detector corre al resolver/crear; acá se dispara creando una a mano y la declarada por el
    recibo aparece en la misma lista, con el nombre del producto."""
    _cobro(
        who="Idiomas Globales Ltd.",
        amount=59000,
        at=_OCT1,
        meta={
            "product": "Lingua — Plan Premium",
            "billing_period": "monthly",
            "renews_on": "2099-11-01",
        },
    )
    r = client.post(
        "/finance/subscriptions",
        json={
            "name": "Gimnasio",
            "amount": 120000,
            "currency": "COP",
            "period": "monthly",
            "next_renewal_on": "2099-10-15",
        },
    )
    assert r.status_code == 201
    creada = r.json()
    assert (
        creada["source"] == "manual" and creada["name"] == "Gimnasio" and creada["pinned"] is True
    )

    items = {i["name"]: i for i in client.get("/finance/subscriptions").json()["items"]}
    assert set(items) == {"Gimnasio", "Lingua — Plan Premium"}
    lingua = items["Lingua — Plan Premium"]
    assert lingua["provider"] == "Idiomas Globales Ltd." and lingua["source"] == "declarada"
    assert lingua["next_renewal_on"] == "2099-11-01" and lingua["period"] == "monthly"

    dup = client.post(
        "/finance/subscriptions",
        json={
            "name": "gimnasio",
            "amount": 1,
            "currency": "COP",
            "period": "monthly",
            "next_renewal_on": "2099-10-15",
        },
    )
    assert dup.status_code == 409


def test_patch_subscription_edit_and_cancel(client: Any, seed_user2: int) -> None:
    sub = client.post(
        "/finance/subscriptions",
        json={
            "name": "Revista",
            "amount": 30000,
            "currency": "COP",
            "period": "monthly",
            "next_renewal_on": "2099-10-05",
        },
    ).json()

    r = client.patch(
        f"/finance/subscriptions/{sub['id']}",
        json={"name": "Revista digital", "amount": 35000, "period": "yearly"},
    )
    assert r.status_code == 200
    body = r.json()
    assert (body["name"], body["amount_typical"], body["period"]) == (
        "Revista digital",
        35000,
        "yearly",
    )

    r = client.patch(f"/finance/subscriptions/{sub['id']}", json={"status": "cancelada"})
    assert r.status_code == 200 and r.json()["status"] == "cancelada"
    assert client.get("/finance/subscriptions").json()["items"] == []  # ya no se lista

    assert client.patch("/finance/subscriptions/999999", json={"amount": 1}).status_code == 404
    assert (
        client.patch(f"/finance/subscriptions/{sub['id']}", json={"amount": 0}).status_code == 422
    )
    with connection() as c:
        ajena = c.execute(
            text(
                "INSERT INTO mod_finance_subscriptions (user_id, provider, provider_key, currency) "
                "VALUES (:u, 'De otro', 'name:de otro', 'COP') RETURNING id"
            ),
            {"u": seed_user2},
        ).scalar_one()
    assert client.patch(f"/finance/subscriptions/{ajena}", json={"amount": 5}).status_code == 404
