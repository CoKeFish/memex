"""Compuerta temporal del dedup cuando una fila tiene SOLO fecha: días calendario, no horas.

Caso de origen (2026-10-01): el extracto del banco fechó un cobro el día 2 y el recibo del comercio
lo fechó el 3 a las 10:21. La fila del extracto vive a la medianoche del 2 (placeholder), así que
medido en horas quedaban a 34 h y la ventana de 30 h los dejaba fuera: el mismo pago contaba dos
veces. Un recibo del día 3 a las 05:00 (29 h) sí entraba. Lo que se sabe de una fila sin hora es
el día; se compara el día."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal

from memex.core.localtime import LOCAL_TZ
from memex.modules.finance.dedup import (
    LAG_SIGNAL,
    POSTING_LAG_DAYS,
    PRECISION_DATE,
    PRECISION_DATETIME,
    PRECISION_INFERRED,
    DedupRow,
    mark_duplicates,
)


def _row(tid: int, at: datetime, precision: str, *, who: str, observer: str) -> DedupRow:
    return DedupRow(
        transaction_id=tid,
        direction="egreso",
        amount=Decimal("18500"),
        currency="COP",
        category="entretenimiento",
        counterparty=who,
        place="",
        occurred_at=at,
        precision=precision,
        source_inbox_ids=frozenset({tid}),
        observers=frozenset({observer}),
    )


def _local(day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(2026, 3, day, hour, minute, tzinfo=LOCAL_TZ)


def _extracto(day: int) -> DedupRow:
    return _row(1, _local(day), PRECISION_DATE, who="Tienda de apps", observer="documentos")


def _recibo(day: int, hour: int, precision: str = PRECISION_DATETIME) -> DedupRow:
    return _row(2, _local(day, hour, 21), precision, who="Estudio X", observer="email:tienda.com")


def test_date_only_row_pairs_with_the_next_day_whatever_the_hour() -> None:
    """El día de al lado es el día de al lado: a las 05:00 o a las 22:00."""
    for hour in (5, 10, 22):
        pairs = mark_duplicates([_recibo(3, hour)], [_extracto(2)])
        assert len(pairs) == 1, f"recibo del día siguiente a las {hour}:21"
        assert pairs[0].decision == "candidate"  # lo decide el juez; nunca se auto-confirma


def test_date_only_row_pairs_with_the_previous_day_too() -> None:
    assert len(mark_duplicates([_recibo(1, 9)], [_extracto(2)])) == 1


def test_posting_lag_of_a_few_days_is_still_a_candidate_marked_as_lag() -> None:
    """El banco suele fechar el cobro varios días después del recibo. Hasta `POSTING_LAG_DAYS` el
    par va al juez, marcado como desfase; más allá, ya no es el mismo cobro."""
    for day in (4, 6):  # 2 y 4 días después de la fila del extracto
        (pair,) = mark_duplicates([_recibo(day, 10)], [_extracto(2)])
        assert pair.decision == "candidate" and LAG_SIGNAL in pair.reason.split("+")
    assert POSTING_LAG_DAYS == 4
    assert mark_duplicates([_recibo(7, 10)], [_extracto(2)]) == []
    # A un día no es desfase: es la holgura normal.
    (near,) = mark_duplicates([_recibo(3, 10)], [_extracto(2)])
    assert LAG_SIGNAL not in near.reason.split("+")


def test_lag_needs_the_usual_corroboration() -> None:
    """Dos filas de extractos (mismo observador) con otra contraparte y tres días de diferencia
    son dos movimientos: el desfase no baja la exigencia."""
    a = _row(1, _local(2), PRECISION_DATE, who="Carlos Mejía", observer="documentos")
    b = _row(2, _local(5), PRECISION_DATE, who="Banco del Centro", observer="documentos")
    assert mark_duplicates([b], [a]) == []
    # Misma contraparte en dos extractos seguidos: sí lo mira el juez.
    c = _row(3, _local(5), PRECISION_DATE, who="Carlos Mejía", observer="documentos")
    assert len(mark_duplicates([c], [a])) == 1


def test_lag_does_not_apply_across_currencies() -> None:
    """Entre monedas el monto es aproximado: el desfase largo emparejaría cualquier cosa. Ahí
    sigue valiendo solo el día de al lado."""
    extracto = _extracto(2)
    dolares = replace(_recibo(5, 10), amount=Decimal("4.63"), currency="USD")
    rates = {"COP": Decimal("1"), "USD": Decimal("4000")}
    tol = Decimal("0.05")
    assert mark_duplicates([dolares], [extracto], fx_rates=rates, fx_tolerance=tol) == []
    al_lado = replace(_recibo(3, 10), amount=Decimal("4.63"), currency="USD")
    assert len(mark_duplicates([al_lado], [extracto], fx_rates=rates, fx_tolerance=tol)) == 1


def test_a_receipt_pairs_only_with_the_closest_row_of_a_statement() -> None:
    """Un recibo no puede ser a la vez la fila del día 4 y la del día 6 del mismo extracto: por
    desfase solo se empareja con la más cercana. Y si hay una a un día, el desfase no cuenta."""

    def fila(tid: int, day: int) -> DedupRow:
        row = _row(tid, _local(day), PRECISION_DATE, who="Tienda de apps", observer="documentos")
        return replace(row, source_inbox_ids=frozenset({100}))  # las dos filas, mismo extracto

    recibo = _row(9, _local(2, 10, 21), PRECISION_DATETIME, who="Estudio X", observer="email:t.com")
    pairs = mark_duplicates([recibo], [fila(1, 4), fila(2, 6)])
    assert [(p.a_id, p.b_id) for p in pairs] == [(1, 9)]
    pairs = mark_duplicates([recibo], [fila(1, 3), fila(2, 5)])
    assert [(p.a_id, p.b_id) for p in pairs] == [(1, 9)]
    assert LAG_SIGNAL not in pairs[0].reason.split("+")


def test_rows_without_a_date_only_side_keep_the_hour_window() -> None:
    """Sin una fila de solo-fecha no cambia nada: recepción inferida vs hora real se mide en horas
    (30 h), que es una holgura de recepción, no de calendario."""
    inferida = _row(1, _local(2), PRECISION_INFERRED, who="Tienda", observer="documentos")
    assert mark_duplicates([_recibo(3, 5)], [inferida]) != []  # 29 h
    assert mark_duplicates([_recibo(3, 10)], [inferida]) == []  # 34 h
