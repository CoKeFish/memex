"""Operaciones manuales sobre el pago CONSOLIDADO — la vía del agente para corregir/consultar.

Operan sobre `mod_finance_consolidated` (la entidad canónica que leen el dashboard y el API),
no sobre las crudas. Hoy: asociar un lugar del catálogo (`set_place` — el camino intermedio
mientras no existe la app de pings: el agente registra "este pago fue en X") y el detalle con el
lugar resuelto (`show_transaction`). Jerarquía de confianza: si después el seam GPS resuelve un
lugar para alguna cruda del grupo, ese pisa la asociación manual (el ping es la única fuente
fiable de posición).

Validaciones con `ValueError` (mensaje para el agente, no traceback); la CLI las reporta y sale 1.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.geo.places import get_place
from memex.logging import get_logger
from memex.relations.edges import Ref
from memex.relations.graph_writer import delete_vertex

_log = get_logger("memex.modules.finance.manual")


def show_transaction(conn: Connection, user_id: int, consolidated_id: int) -> dict[str, Any] | None:
    """El detalle de un pago consolidado con su lugar resuelto (LEFT JOIN al catálogo), o None si
    no existe (o está tombstoneado por un merge)."""
    row = (
        conn.execute(
            text(
                """
                SELECT c.id, c.direction, c.status, c.kind, c.amount, c.currency, c.category,
                       c.counterparty, c.counterparty_identity_id, c.place, c.occurred_at,
                       c.occurred_at_precision, c.description, c.winner_transaction_id,
                       c.place_id, p.name AS place_name, p.formatted_address AS place_address,
                       c.created_at, c.updated_at
                FROM mod_finance_consolidated c
                LEFT JOIN geo_places p ON p.id = c.place_id
                WHERE c.id = :cid AND c.user_id = :uid AND NOT c.deleted
                """
            ),
            {"cid": consolidated_id, "uid": user_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    out = dict(row)
    out["amount"] = float(out["amount"])
    return out


def remove_transaction(conn: Connection, user_id: int, consolidated_id: int) -> dict[str, Any]:
    """Borra DEFINITIVAMENTE un pago consolidado y sus transacciones crudas: la vía para deshacer
    un registro (del bot, que registra facturas sin confirmar, o del agente). Físico y no
    tombstone porque finanzas no tiene `deleted_source`: `run_consolidation` resucita `deleted`
    mientras queden crudas. Cascada por FK: links, candidatos de dedup, cargos de suscripción. El
    vértice del grafo sale por `delete_vertex` (chokepoint). Si las crudas vinieron de un
    correo/extracto, reprocesar ESE mensaje lo traería de vuelta. `ValueError` si no existe."""
    detail = show_transaction(conn, user_id, consolidated_id)
    if detail is None:
        raise ValueError(f"el pago consolidado #{consolidated_id} no existe")
    tx_ids = [
        int(r[0])
        for r in conn.execute(
            text(
                "SELECT transaction_id FROM mod_finance_transaction_links "
                "WHERE consolidated_id = :cid AND user_id = :uid ORDER BY transaction_id"
            ),
            {"cid": consolidated_id, "uid": user_id},
        )
    ]
    delete_vertex(conn, user_id, Ref("finance", consolidated_id))
    if tx_ids:
        conn.execute(
            text("DELETE FROM mod_finance_transactions WHERE user_id = :uid AND id = ANY(:ids)"),
            {"uid": user_id, "ids": tx_ids},
        )
    conn.execute(
        text("DELETE FROM mod_finance_consolidated WHERE id = :cid AND user_id = :uid"),
        {"cid": consolidated_id, "uid": user_id},
    )
    _log.info(
        "finance.manual.removed",
        user_id=user_id,
        consolidated_id=consolidated_id,
        transactions=tx_ids,
        amount=str(detail["amount"]),
        counterparty=detail["counterparty"],
    )
    return {
        "removed": consolidated_id,
        "transactions": tx_ids,
        "amount": detail["amount"],
        "currency": detail["currency"],
        "counterparty": detail["counterparty"],
        "occurred_at": detail["occurred_at"],
    }


def set_place(
    conn: Connection, user_id: int, consolidated_id: int, place_id: int | None
) -> dict[str, Any]:
    """Asocia (o limpia, con None) un lugar del catálogo al pago consolidado. Valida que el pago
    y el lugar existan y sean del user. Devuelve el detalle actualizado (`show_transaction`)."""
    if show_transaction(conn, user_id, consolidated_id) is None:
        raise ValueError(f"el pago consolidado #{consolidated_id} no existe")
    if place_id is not None and get_place(conn, user_id, place_id) is None:
        raise ValueError(
            f"el lugar #{place_id} no está en el catálogo (listalos con 'memex-geo places')"
        )
    conn.execute(
        text(
            "UPDATE mod_finance_consolidated SET place_id = :pid, updated_at = NOW() "
            "WHERE id = :cid AND user_id = :uid"
        ),
        {"pid": place_id, "cid": consolidated_id, "uid": user_id},
    )
    _log.info(
        "finance.place_set", user_id=user_id, consolidated_id=consolidated_id, place_id=place_id
    )
    detail = show_transaction(conn, user_id, consolidated_id)
    assert detail is not None  # recién validado arriba, misma tx
    return detail


#: Claves de agregación de `summarize_transactions` → expresión SQL del grupo.
SUMMARY_KEYS: dict[str, str] = {
    "counterparty": "COALESCE(NULLIF(btrim(c.counterparty), ''), '(sin contraparte)')",
    "category": "c.category",
    "month": "to_char(c.occurred_at AT TIME ZONE 'America/Bogota', 'YYYY-MM')",
    "currency": "c.currency",
}


_EGRESOS = "COALESCE(SUM(c.amount) FILTER (WHERE c.direction = 'egreso' AND c.kind = 'pago'), 0)"
_INGRESOS = "COALESCE(SUM(c.amount) FILTER (WHERE c.direction = 'ingreso' AND c.kind = 'pago'), 0)"
_REEMBOLSOS = "COALESCE(SUM(c.amount) FILTER (WHERE c.kind = 'reembolso'), 0)"


def _filters(
    *,
    q: str | None,
    category: str | None,
    direction: str | None,
    status: str | None,
    since: date | None,
    until: date | None,
) -> tuple[list[str], dict[str, Any]]:
    where = ["c.user_id = :uid", "NOT c.deleted"]
    params: dict[str, Any] = {}
    if q:
        where.append("(c.counterparty ILIKE :q OR c.description ILIKE :q OR c.place ILIKE :q)")
        params["q"] = f"%{q}%"
    if category:
        where.append("c.category = :category")
        params["category"] = category
    if direction:
        where.append("c.direction = :direction")
        params["direction"] = direction
    if status and status != "all":
        where.append("c.status = :status")
        params["status"] = status
    if since is not None:
        where.append("c.occurred_at >= :since")
        params["since"] = since
    if until is not None:
        where.append("c.occurred_at < :until")
        params["until"] = until
    return where, params


def list_transactions(
    conn: Connection,
    user_id: int,
    *,
    q: str | None = None,
    category: str | None = None,
    direction: str | None = None,
    status: str | None = "completada",
    since: date | None = None,
    until: date | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Pagos CONSOLIDADOS (la vista deduplicada) filtrados por texto (contraparte/descripción/
    lugar), rubro, sentido, estado (default solo `completada`: plata que se movió; `all` = todos)
    y rango de fechas; los más recientes primero. Entrada del agente para «qué gasté en X».
    Devuelve filas públicas (amount float)."""
    where, params = _filters(
        q=q, category=category, direction=direction, status=status, since=since, until=until
    )
    params.update({"uid": user_id, "limit": limit})
    rows = (
        conn.execute(
            text(
                f"""
                SELECT c.id, c.direction, c.status, c.kind, c.amount, c.currency, c.category,
                       c.counterparty, c.place, c.occurred_at, c.occurred_at_precision,
                       c.description, p.name AS place_name
                FROM mod_finance_consolidated c
                LEFT JOIN geo_places p ON p.id = c.place_id
                WHERE {" AND ".join(where)}
                ORDER BY c.occurred_at DESC, c.id DESC
                LIMIT :limit
                """
            ),
            params,
        )
        .mappings()
        .all()
    )
    out = []
    for r in rows:
        d = dict(r)
        d["amount"] = float(d["amount"])
        out.append(d)
    return out


def pending_payments(
    conn: Connection,
    user_id: int,
    *,
    resolve_days: int = 30,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Pagos FALLIDOS o PENDIENTES (egresos) sin un pago `completada` posterior a la misma
    contraparte dentro de `resolve_days`: lo que falta regularizar. Es la vista determinista que
    reemplaza a los asuntos «Pagos <servicio>» (decisión 2026-09-09: finanzas guarda el hecho; un
    asunto solo si hay mora con consecuencia). Los más recientes primero.

    Dos cosas la mantienen honesta (2026-10-01): no lista lo que el dueño ya resolvió
    (`resolution`: «ya lo pagué» / «no aplica»), y junta en UNA fila la misma obligación contada
    dos veces — la factura emitida (`pendiente`) y el intento de cobro que falló (`fallida`), del
    mismo proveedor y monto con pocos días de diferencia. `twin_ids` lleva las que se plegaron.
    Tampoco lista el cobro de una reserva que un mensaje CANCELÓ (el evento del calendario que
    salió de los mismos correos quedó `cancelado` y no hay otro vivo).
    """
    rows = (
        conn.execute(
            text(
                """
                SELECT c.id, c.status, c.kind, c.amount, c.currency, c.category, c.counterparty,
                       c.occurred_at, c.description,
                       (CURRENT_DATE - c.occurred_at::date) AS age_days,
                       (SELECT max(NULLIF(t.metadata->>'product', ''))
                        FROM mod_finance_transaction_links l
                        JOIN mod_finance_transactions t ON t.id = l.transaction_id
                        WHERE l.consolidated_id = c.id) AS product,
                       (SELECT COALESCE(array_agg(DISTINCT x ORDER BY x), '{}')
                        FROM mod_finance_transaction_links l
                        JOIN mod_finance_transactions t ON t.id = l.transaction_id,
                        unnest(t.source_inbox_ids) AS x
                        WHERE l.consolidated_id = c.id) AS source_inbox_ids
                FROM mod_finance_consolidated c
                WHERE c.user_id = :uid AND NOT c.deleted AND c.direction = 'egreso'
                  AND c.status IN ('fallida', 'pendiente')
                  AND c.resolution IS NULL
                  -- La reserva o el compromiso del que salió el cobro se CANCELÓ por mensaje
                  -- (`calendar/cambios`: «Booking cancelled») y no quedó versión viva: ya no
                  -- hay nada que pagar (2026-10-20: una reserva de hostal cancelada seguía en
                  -- «pagos por resolver»). Un evento reprogramado sigue vivo y no cuenta.
                  AND NOT EXISTS (
                      SELECT 1 FROM mod_finance_transaction_links l
                      JOIN mod_finance_transactions t ON t.id = l.transaction_id
                      JOIN mod_calendar_events e
                        ON e.user_id = c.user_id AND e.source_inbox_ids && t.source_inbox_ids
                       AND e.provider_status = 'cancelled'
                       AND e.metadata->>'cancelled_kind' = 'cancelado'
                      WHERE l.consolidated_id = c.id
                        AND NOT EXISTS (
                            SELECT 1 FROM mod_calendar_events v
                            WHERE v.user_id = c.user_id
                              AND v.source_inbox_ids && t.source_inbox_ids
                              AND v.provider_status IS DISTINCT FROM 'cancelled'))
                  AND NOT EXISTS (
                      SELECT 1 FROM mod_finance_consolidated d
                      WHERE d.user_id = c.user_id AND NOT d.deleted AND d.status = 'completada'
                        AND d.kind = 'pago' AND d.direction = 'egreso'
                        AND lower(d.counterparty) = lower(c.counterparty)
                        AND d.occurred_at >= c.occurred_at
                        AND d.occurred_at < c.occurred_at + make_interval(days => :days))
                ORDER BY c.occurred_at DESC, c.id DESC
                LIMIT :limit
                """
            ),
            {"uid": user_id, "days": resolve_days, "limit": limit},
        )
        .mappings()
        .all()
    )
    from memex.modules.calendar.cambios import mensajes_de_reservas_canceladas

    # Lo que cobraba una reserva que otro mensaje canceló (por el código de la reserva, aunque el
    # aviso de cobro no haya dejado evento propio): ya no hay nada que pagar.
    de_canceladas = mensajes_de_reservas_canceladas(conn, user_id)
    out: list[dict[str, Any]] = []
    for r in rows:
        if de_canceladas and set(r["source_inbox_ids"] or ()) & de_canceladas:
            continue
        d = dict(r)
        d["amount"] = float(d["amount"])
        d["age_days"] = int(d["age_days"] or 0)
        d["product"] = str(d.get("product") or "")
        d["twin_ids"] = []
        d["source_inbox_ids"] = [int(x) for x in (d.get("source_inbox_ids") or [])]
        twin = next((k for k in out if _same_obligation(k, d)), None)
        if twin is None:
            out.append(d)
            continue
        # Vienen del más nuevo al más viejo: la fila que queda es la más reciente. Si alguna de
        # las dos dice «falló», eso es lo que hay que saber (la factura sola no dice que falló).
        twin["twin_ids"].append(int(d["id"]))
        twin["source_inbox_ids"] = sorted({*twin["source_inbox_ids"], *d["source_inbox_ids"]})
        if d["status"] == "fallida":
            twin["status"] = "fallida"
    return _sin_pagados(conn, user_id, out, resolve_days)


def _sin_pagados(
    conn: Connection, user_id: int, rows: list[dict[str, Any]], resolve_days: int
) -> list[dict[str, Any]]:
    """Saca los cobros que un pago REAL posterior ya saldó aunque el comercio venga escrito de otra
    forma («VELOZ» en el aviso de cobro, «Veloz SE» en el recibo; 2026-10-20). El SQL ya descarta el
    nombre idéntico; acá se compara con `mismo_comercio` + misma moneda + mismo monto, dentro de la
    ventana de `resolve_days` desde el cobro."""
    if not rows:
        return rows
    desde = min(r["occurred_at"] for r in rows)
    pagos = (
        conn.execute(
            text(
                """
                SELECT counterparty, currency, amount, occurred_at
                FROM mod_finance_consolidated
                WHERE user_id = :uid AND NOT deleted AND status = 'completada' AND kind = 'pago'
                  AND direction = 'egreso' AND occurred_at >= :desde
                """
            ),
            {"uid": user_id, "desde": desde},
        )
        .mappings()
        .all()
    )

    def saldado(r: dict[str, Any]) -> bool:
        for pg in pagos:
            delta = pg["occurred_at"] - r["occurred_at"]
            if (
                pg["currency"] == r["currency"]
                and _same_amount(float(pg["amount"]), float(r["amount"]))
                and delta.total_seconds() >= 0
                and delta.days < resolve_days
                and mismo_comercio(str(pg["counterparty"] or ""), str(r["counterparty"] or ""))
            ):
                return True
        return False

    return [r for r in rows if not saldado(r)]


#: Ventana (días) en la que una factura y el intento de cobro, o un pago real, son la MISMA
#: obligación: el proveedor emite, intenta cobrar y reintenta dentro de unos pocos días.
OBLIGATION_WINDOW_DAYS = 10
#: Tolerancia relativa del monto para llamarlo el mismo cobro (redondeos, centavos de impuestos).
OBLIGATION_AMOUNT_TOLERANCE = 0.01
#: Lo que el dueño puede decir de un cobro que no se movió.
RESOLUTIONS: tuple[str, ...] = ("pagado", "descartado")


#: Formas jurídicas que no cambian QUIÉN cobra («Veloz SE» = «VELOZ», «Domilo S.A.S.» = «Domilo»).
_FORMAS_JURIDICAS = frozenset(
    {
        "se",
        "sa",
        "sas",
        "ltda",
        "inc",
        "llc",
        "ltd",
        "gmbh",
        "bv",
        "srl",
        "sl",
        "co",
        "corp",
        "plc",
        "limited",
        "spa",
        "ag",
        "nv",
        "sociedad",
        "anonima",
        "cia",
    }
)


def _palabras_comercio(nombre: str) -> tuple[str, ...]:
    import re
    import unicodedata

    plano = unicodedata.normalize("NFKD", nombre.lower())
    plano = "".join(ch for ch in plano if not unicodedata.combining(ch))
    palabras = re.findall(r"[a-z0-9]+", plano.replace(".", ""))
    return tuple(w for w in palabras if w not in _FORMAS_JURIDICAS)


def mismo_comercio(a: str, b: str) -> bool:
    """¿Dos nombres son el mismo comercio? Iguales sin mayúsculas, tildes, puntuación ni forma
    jurídica, o uno es el comienzo del otro palabra por palabra («Veloz» / «Veloz Bus»). Nunca por
    una sola palabra genérica corta: «la» no empareja con «La Rebaja»."""
    pa, pb = _palabras_comercio(a), _palabras_comercio(b)
    if not pa or not pb:
        return False
    if pa == pb:
        return True
    corto, largo = (pa, pb) if len(pa) <= len(pb) else (pb, pa)
    return largo[: len(corto)] == corto and len("".join(corto)) >= 4


def _same_amount(a: float, b: float) -> bool:
    return abs(a - b) <= OBLIGATION_AMOUNT_TOLERANCE * max(a, b)


def _same_obligation(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """¿Dos filas sin resolver son el mismo cobro contado dos veces? Mismo proveedor (con nombre),
    misma moneda, mismo monto y pocos días de diferencia."""
    return (
        mismo_comercio(str(a["counterparty"] or ""), str(b["counterparty"] or ""))
        and a["currency"] == b["currency"]
        and _same_amount(float(a["amount"]), float(b["amount"]))
        and abs((a["occurred_at"] - b["occurred_at"]).days) <= OBLIGATION_WINDOW_DAYS
    )


def _unsettled_row(conn: Connection, user_id: int, consolidated_id: int) -> dict[str, Any] | None:
    row = (
        conn.execute(
            text(
                "SELECT id, status, amount, currency, counterparty, occurred_at, resolution, "
                "settled_by_id FROM mod_finance_consolidated "
                "WHERE id = :cid AND user_id = :uid AND NOT deleted AND direction = 'egreso'"
            ),
            {"cid": consolidated_id, "uid": user_id},
        )
        .mappings()
        .first()
    )
    return None if row is None else dict(row)


def _real_payment(conn: Connection, user_id: int, row: dict[str, Any]) -> int | None:
    """El pago REAL de esa obligación, si memex ya lo tiene: un egreso `completada` que no es una
    resolución del dueño, del mismo proveedor y monto, cerca en el tiempo. Si existe, «ya lo
    pagué» no debe sumar otra vez la misma plata."""
    who = str(row["counterparty"] or "").strip()
    if not who:
        return None
    candidatos = conn.execute(
        text(
            """
            SELECT d.id, d.counterparty FROM mod_finance_consolidated d
            WHERE d.user_id = :uid AND NOT d.deleted AND d.id <> :cid
              AND d.direction = 'egreso' AND d.kind = 'pago' AND d.status = 'completada'
              AND d.resolution IS NULL AND d.currency = :cur
              AND abs(d.amount - :amount) <= :tol * GREATEST(d.amount, :amount)
              AND d.occurred_at BETWEEN :at - make_interval(days => :win)
                                    AND :at + make_interval(days => :win)
            ORDER BY abs(extract(epoch FROM d.occurred_at - :at))
            """
        ),
        {
            "uid": user_id,
            "cid": int(row["id"]),
            "cur": row["currency"],
            "amount": row["amount"],
            "tol": OBLIGATION_AMOUNT_TOLERANCE,
            "at": row["occurred_at"],
            "win": OBLIGATION_WINDOW_DAYS,
        },
    ).all()
    # El mismo comercio aunque venga escrito de otra forma («VELOZ» / «Veloz SE»).
    return next((int(c[0]) for c in candidatos if mismo_comercio(str(c[1] or ""), who)), None)


def resolve_pending(
    conn: Connection, user_id: int, consolidated_id: int, resolution: str
) -> dict[str, Any]:
    """La palabra del dueño sobre un cobro que no se movió.

    - `pagado` («ya lo pagué»): sale de lo pendiente y pasa a contar como gasto en su fecha
      (`status='completada'`), SALVO que memex ya tenga el pago real de esa misma obligación
      (`settled_by_id`): entonces solo se cierra, sin sumar dos veces.
    - `descartado` («no aplica»): sale de lo pendiente y no cuenta (no era una deuda, o está
      registrado de otra forma).

    Las filas gemelas (la factura y el intento fallido del mismo cobro) se cierran juntas y
    apuntan a la que queda. `ValueError` si no existe, si ya figura pagado o el valor no sirve.
    """
    if resolution not in RESOLUTIONS:
        raise ValueError(f"resolución inválida: {resolution!r}; válidas: {', '.join(RESOLUTIONS)}")
    row = _unsettled_row(conn, user_id, consolidated_id)
    if row is None:
        raise ValueError(f"el pago #{consolidated_id} no existe")
    if row["status"] == "completada" and row["resolution"] is None:
        raise ValueError(f"el pago #{consolidated_id} ya figura como pagado")
    settled_by = _real_payment(conn, user_id, row) if resolution == "pagado" else None
    twins = [
        int(r["id"])
        for r in conn.execute(
            text(
                "SELECT id, amount, currency, counterparty, occurred_at "
                "FROM mod_finance_consolidated WHERE user_id = :uid AND NOT deleted "
                "AND direction = 'egreso' AND status IN ('fallida', 'pendiente') "
                "AND resolution IS NULL AND id <> :cid"
            ),
            {"uid": user_id, "cid": consolidated_id},
        ).mappings()
        if _same_obligation(row, dict(r))
    ]
    conn.execute(
        text(
            """
            UPDATE mod_finance_consolidated SET
              resolution = :res, resolved_at = NOW(), settled_by_id = :settled,
              status = CASE WHEN :res = 'pagado' AND CAST(:settled AS BIGINT) IS NULL
                            THEN 'completada' ELSE status END,
              updated_at = NOW()
            WHERE id = :cid AND user_id = :uid
            """
        ),
        {"res": resolution, "settled": settled_by, "cid": consolidated_id, "uid": user_id},
    )
    if twins:
        # La gemela no es otro pago: se cierra apuntando al que cuenta (el real si lo hay, si no
        # la fila que el dueño marcó), así nunca suma.
        conn.execute(
            text(
                "UPDATE mod_finance_consolidated SET resolution = :res, resolved_at = NOW(), "
                "settled_by_id = :settled, updated_at = NOW() "
                "WHERE user_id = :uid AND id = ANY(:ids)"
            ),
            {
                "res": resolution,
                "settled": (settled_by or consolidated_id) if resolution == "pagado" else None,
                "uid": user_id,
                "ids": twins,
            },
        )
    _log.info(
        "finance.pending.resolved",
        user_id=user_id,
        consolidated_id=consolidated_id,
        resolution=resolution,
        settled_by=settled_by,
        twins=twins,
    )
    return {
        "id": consolidated_id,
        "resolution": resolution,
        "counts_as_expense": resolution == "pagado" and settled_by is None,
        "settled_by_id": settled_by,
        "twin_ids": twins,
    }


def _restore_status_sql(where: str) -> str:
    """Devuelve una fila a lo que dicen sus mensajes: el `status` de la cruda ganadora."""
    return f"""
        UPDATE mod_finance_consolidated c SET
          resolution = NULL, resolved_at = NULL, settled_by_id = NULL,
          status = COALESCE((SELECT t.status FROM mod_finance_transactions t
                             WHERE t.id = c.winner_transaction_id), c.status),
          updated_at = NOW()
        WHERE c.user_id = :uid AND {where}
    """


def unresolve_pending(conn: Connection, user_id: int, consolidated_id: int) -> bool:
    """Deshace una resolución (y la de las gemelas que se cerraron con ella): la fila vuelve a lo
    que dicen sus mensajes y reaparece en lo pendiente. False si no había nada que deshacer."""
    row = _unsettled_row(conn, user_id, consolidated_id)
    if row is None or row["resolution"] is None:
        return False
    conn.execute(
        text(_restore_status_sql("(c.id = :cid OR c.settled_by_id = :cid)")),
        {"uid": user_id, "cid": consolidated_id},
    )
    _log.info("finance.pending.unresolved", user_id=user_id, consolidated_id=consolidated_id)
    return True


def reconcile_resolutions(conn: Connection, user_id: int) -> int:
    """El recibo llegó DESPUÉS de que el dueño dijera «ya lo pagué»: ahora hay dos filas contando
    la misma plata. A la que marcó el dueño se le apunta el pago real y deja de sumar (vuelve a
    su estado original, cerrada). Corre tras consolidar. Devuelve cuántas ajustó."""
    rows = (
        conn.execute(
            text(
                "SELECT id, amount, currency, counterparty, occurred_at "
                "FROM mod_finance_consolidated WHERE user_id = :uid AND NOT deleted "
                "AND resolution = 'pagado' AND settled_by_id IS NULL"
            ),
            {"uid": user_id},
        )
        .mappings()
        .all()
    )
    fixed = 0
    for r in rows:
        real = _real_payment(conn, user_id, dict(r))
        if real is None:
            continue
        conn.execute(
            text(
                """
                UPDATE mod_finance_consolidated c SET
                  settled_by_id = :real,
                  status = COALESCE((SELECT t.status FROM mod_finance_transactions t
                                     WHERE t.id = c.winner_transaction_id), c.status),
                  updated_at = NOW()
                WHERE c.id = :cid AND c.user_id = :uid
                """
            ),
            {"real": real, "cid": int(r["id"]), "uid": user_id},
        )
        fixed += 1
    if fixed:
        _log.info("finance.pending.reconciled", user_id=user_id, fixed=fixed)
    return fixed


def summarize_transactions(
    conn: Connection,
    user_id: int,
    *,
    by: str = "counterparty",
    q: str | None = None,
    category: str | None = None,
    direction: str | None = None,
    status: str | None = "completada",
    since: date | None = None,
    until: date | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Totales por `by` (contraparte | rubro | mes | moneda), siempre separados por moneda.
    `egresos`/`ingresos` son pagos; `reembolsos` es plata que volvió (kind reembolso);
    `gasto_neto` = egresos - reembolsos. Solo lo `completada` salvo `status='all'`."""
    if by not in SUMMARY_KEYS:
        raise ValueError(f"by inválido: {by!r}; válidos: {', '.join(SUMMARY_KEYS)}")
    where, params = _filters(
        q=q, category=category, direction=direction, status=status, since=since, until=until
    )
    params.update({"uid": user_id, "limit": limit})
    key = SUMMARY_KEYS[by]
    rows = (
        conn.execute(
            text(
                f"""
                SELECT {key} AS key, c.currency, count(*) AS count,
                       {_EGRESOS} AS egresos, {_INGRESOS} AS ingresos,
                       {_REEMBOLSOS} AS reembolsos,
                       MIN(c.occurred_at) AS first_at, MAX(c.occurred_at) AS last_at
                FROM mod_finance_consolidated c
                WHERE {" AND ".join(where)}
                GROUP BY 1, 2
                ORDER BY ({_EGRESOS} - {_REEMBOLSOS}) DESC, 1
                LIMIT :limit
                """
            ),
            params,
        )
        .mappings()
        .all()
    )
    out = []
    for r in rows:
        d = dict(r)
        for k in ("egresos", "ingresos", "reembolsos"):
            d[k] = float(d[k])
        d["gasto_neto"] = round(d["egresos"] - d["reembolsos"], 2)
        d["count"] = int(d["count"])
        out.append(d)
    return out
