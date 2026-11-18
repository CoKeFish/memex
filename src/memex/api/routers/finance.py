from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from memex.api.auth import current_user_id
from memex.api.schemas import (
    FinancePendingList,
    FinancePendingResolve,
    FinancePendingResolved,
    FinanceRubroList,
    FinanceRubroRemove,
    FinanceRubroSet,
    FinanceRubroSetOut,
    FinanceSubscriptionCreate,
    FinanceSubscriptionList,
    FinanceSubscriptionPatch,
    FinanceSubscriptionRow,
    FinanceTransactionList,
    RecordatorioPolitica,
    RecordatorioSet,
)
from memex.core.localtime import LOCAL_TZ
from memex.core.source import SourceKind
from memex.db import connection
from memex.logging import get_logger
from memex.modules.finance import rubros
from memex.modules.finance.manual import pending_payments, resolve_pending, unresolve_pending
from memex.modules.finance.subscriptions import (
    create_manual,
    detect,
    get_subscription,
    list_subscriptions,
    monthly_commitment,
    update_subscription,
)
from memex.notifications import recordatorios as rec
from memex.sources import kind_for_type, kind_types

#: Tipos de fuente que son un DOCUMENTO subido (extracto del banco, PDF de la carpeta). Un mes
#: sin ninguno de estos solo tiene lo que llegó por correo o notificación: está incompleto.
_DOCUMENT_TYPES = [t for t in kind_types() if kind_for_type(t) is SourceKind.DOCUMENTOS]

router = APIRouter(prefix="/finance", tags=["finance"])

UserID = Annotated[int, Depends(current_user_id)]

_log = get_logger("memex.api.finance")


@router.get("/pending", response_model=FinancePendingList)
async def list_pending(
    user_id: UserID,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    """Pagos fallidos o pendientes SIN un pago exitoso posterior a la misma contraparte (lo que
    falta regularizar). Vista determinista; reemplaza a los asuntos «Pagos <servicio>»."""
    with connection() as conn:
        rows = pending_payments(conn, user_id, resolve_days=days, limit=limit)
    return {"items": rows, "resolve_days": days}


def _pago_exists(conn: Any, user_id: int, transaction_id: int) -> bool:
    return (
        conn.execute(
            text(
                "SELECT 1 FROM mod_finance_consolidated "
                "WHERE id = :i AND user_id = :u AND NOT deleted"
            ),
            {"i": transaction_id, "u": user_id},
        ).first()
        is not None
    )


@router.put("/pending/{transaction_id}/recordatorio", response_model=RecordatorioPolitica)
async def set_pending_recordatorio(
    user_id: UserID, transaction_id: int, body: RecordatorioSet
) -> dict[str, Any]:
    """Cuándo volver a mencionar este pago pendiente (resumen y aviso): `cada_dias` y/o `desde`.
    El pago sigue en la vista de finanzas; solo cambia con qué frecuencia se recuerda."""
    with connection() as conn:
        if not _pago_exists(conn, user_id, transaction_id):
            raise HTTPException(status_code=404, detail="pago no encontrado")
        try:
            pol = rec.set_policy(
                conn,
                user_id,
                "pago",
                transaction_id,
                cada_dias=body.cada_dias,
                desde=body.desde,
                nota=body.nota,
                today=datetime.now(LOCAL_TZ).date(),
            )
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
    _log.info("finance.api.recordatorio", transaction_id=transaction_id, politica=pol.describe())
    out = rec.as_dict(pol)
    assert out is not None
    return out


@router.delete("/pending/{transaction_id}/recordatorio", status_code=204)
async def clear_pending_recordatorio(user_id: UserID, transaction_id: int) -> None:
    with connection() as conn:
        if not _pago_exists(conn, user_id, transaction_id):
            raise HTTPException(status_code=404, detail="pago no encontrado")
        rec.clear_policy(conn, user_id, "pago", transaction_id)


@router.put("/pending/{transaction_id}/resolucion", response_model=FinancePendingResolved)
async def resolve_pending_endpoint(
    user_id: UserID, transaction_id: int, body: FinancePendingResolve
) -> dict[str, Any]:
    """«Ya lo pagué» / «no aplica» sobre un cobro fallido o pendiente. `pagado` lo cuenta como
    gasto en su fecha salvo que el pago real ya esté registrado (ahí solo se cierra, sin sumar dos
    veces); `descartado` lo saca de lo pendiente sin contarlo. Cierra también la fila gemela del
    mismo cobro (la factura y el intento fallido). 404 si no existe; 409 si ya figura pagado."""
    with connection() as conn:
        if not _pago_exists(conn, user_id, transaction_id):
            raise HTTPException(status_code=404, detail="pago no encontrado")
        try:
            out = resolve_pending(conn, user_id, transaction_id, body.resolution)
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        # Si de esto depende una suscripción (el cobro del mes que se dio por pagado), que la
        # lista lo refleje ya, sin esperar al próximo ciclo.
        detect(conn, user_id)
    return out


@router.delete("/pending/{transaction_id}/resolucion", status_code=204)
async def unresolve_pending_endpoint(user_id: UserID, transaction_id: int) -> None:
    """Deshace la resolución: la fila vuelve a lo que dicen sus mensajes y reaparece en lo
    pendiente. 404 si no existe o no estaba resuelta."""
    with connection() as conn:
        if not unresolve_pending(conn, user_id, transaction_id):
            raise HTTPException(status_code=404, detail="ese pago no tiene una resolución")
        detect(conn, user_id)


def _subs_payload(conn: Any, user_id: int, *, include_inactive: bool, limit: int) -> dict[str, Any]:
    return {
        "items": list_subscriptions(conn, user_id, include_inactive=include_inactive, limit=limit),
        "monthly_commitment": monthly_commitment(conn, user_id),
    }


@router.get("/subscriptions", response_model=FinanceSubscriptionList)
async def list_subs(
    user_id: UserID,
    include_inactive: bool = Query(default=False, description="incluye canceladas y descartadas"),
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    """Los cobros que se repiten, lo más próximo a renovar primero, con el compromiso mensual por
    moneda. Salen de lo que un recibo declara, del ritmo de los cargos o de lo que cargó el dueño;
    el detector corre con cada ciclo de finanzas (y a mano: `memex-finance subs-detect`)."""
    with connection() as conn:
        return _subs_payload(conn, user_id, include_inactive=include_inactive, limit=limit)


@router.post("/subscriptions", response_model=FinanceSubscriptionRow, status_code=201)
async def create_sub(user_id: UserID, body: FinanceSubscriptionCreate) -> dict[str, Any]:
    """Alta a mano de una suscripción que el detector no ve (otro medio de pago, o todavía sin
    cobros). Queda fijada. 409 si ya hay una de ese proveedor en esa moneda."""
    with connection() as conn:
        try:
            row = create_manual(
                conn,
                user_id,
                name=body.name,
                amount=body.amount,
                currency=body.currency,
                period=body.period,
                next_renewal_on=body.next_renewal_on,
                provider=body.provider,
                notes=body.notes,
            )
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e)) from e
        # Si ya hay cobros de ese proveedor, que se le cuelguen ahora.
        detect(conn, user_id)
        fresh = get_subscription(conn, user_id, int(row["id"]))
    return fresh or row


@router.patch("/subscriptions/{subscription_id}", response_model=FinanceSubscriptionRow)
async def patch_sub(
    user_id: UserID, subscription_id: int, body: FinanceSubscriptionPatch
) -> dict[str, Any]:
    """Corrige una suscripción (nombre, monto, periodo, próxima renovación, nota) o cambia su
    estado: `cancelada` (dejaste de pagarla), `descartada` (no era una suscripción; no se vuelve
    a proponer) o `activa`. Lo que tocás queda fijado: el detector no lo pisa. 404 si no existe."""
    fields = body.model_dump(exclude_unset=True)
    with connection() as conn:
        try:
            row = update_subscription(conn, user_id, subscription_id, **fields)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
    if row is None:
        raise HTTPException(status_code=404, detail="suscripción no encontrada")
    return row


@router.get("/transactions", response_model=FinanceTransactionList)
async def list_transactions(
    user_id: UserID,
    direction: str | None = Query(default=None, description="ingreso | egreso"),
    status: str = Query(
        default="completada",
        description=(
            "completada (default: solo plata que se movió) | fallida | pendiente | all (todas)"
        ),
    ),
    kind: str | None = Query(default=None, description="pago | reembolso"),
    currency: str | None = None,
    since: date | None = None,
    until: date | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    cursor: int | None = Query(default=None, description="id > cursor for pagination"),
) -> dict[str, Any]:
    """Lista las transacciones CONSOLIDADAS del módulo finance (`mod_finance_consolidated`, no
    borradas) — la vista deduplicada (un cargo reportado por dos fuentes aparece UNA vez).

    Devuelve filas canónicas; el dashboard agrega en el cliente (KPIs, por mes/categoría). La
    paginación es por cursor (`id > :cur`) igual que `/inbox`. Los filtros `direction`/`currency`/
    `since`/`until` espejan el patrón de `/inbox`.

    `status` (0090) filtra por defecto a `completada`: la plata que efectivamente se movió. Un
    consumidor que quiera ver los cobros fallidos o lo pendiente por pagar lo pide explícito
    (`status=fallida|pendiente|all`). `kind` separa pagos de reembolsos (un reembolso es `ingreso`
    pero descuenta del gasto, no suma a lo que entró; el cliente lo trata así).
    """
    where: list[str] = ["c.user_id = :uid", "NOT c.deleted"]
    params: dict[str, Any] = {"uid": user_id, "limit": limit, "doc_types": _DOCUMENT_TYPES}

    if direction is not None:
        where.append("c.direction = :direction")
        params["direction"] = direction
    if status != "all":
        where.append("c.status = :status")
        params["status"] = status
    if kind is not None:
        where.append("c.kind = :kind")
        params["kind"] = kind
    if currency is not None:
        where.append("c.currency = :currency")
        params["currency"] = currency
    if since is not None:
        where.append("c.occurred_at >= :since")
        params["since"] = since
    if until is not None:
        where.append("c.occurred_at < :until")
        params["until"] = until
    if cursor is not None:
        where.append("c.id > :cur")
        params["cur"] = cursor

    # `evidence` y `source_inbox_ids` no están en el consolidado: se traen de las crudas
    # (`mod_finance_transactions`) — la evidencia de la GANADORA (`winner_transaction_id`) y la
    # unión de mensajes de TODAS las crudas enlazadas. El subquery agrupado por `consolidated_id`
    # no multiplica filas del consolidado; degradan a '' / [] si faltan winner/links.
    sql = f"""
        SELECT c.id, c.direction, c.status, c.kind, c.amount, c.currency, c.category,
               c.counterparty, c.place, c.occurred_at, c.occurred_at_precision, c.description,
               c.created_at, c.resolution,
               p.name AS place_name, p.formatted_address AS place_address,
               COALESCE(w.evidence, '') AS evidence,
               COALESCE(sib.ids, ARRAY[]::bigint[]) AS source_inbox_ids,
               COALESCE(sib.from_document, FALSE) AS from_document,
               COALESCE(prod.product, '') AS product
        FROM mod_finance_consolidated c
        LEFT JOIN geo_places p ON p.id = c.place_id
        LEFT JOIN mod_finance_transactions w ON w.id = c.winner_transaction_id
        -- El producto lo puede traer cualquiera de las crudas (el recibo del comercio lo dice; la
        -- alerta del banco no). Aparte de `sib`: aquel depende de los mensajes de origen, y un
        -- registro del agente no tiene ninguno.
        LEFT JOIN (
            SELECT l.consolidated_id, max(NULLIF(t.metadata->>'product', '')) AS product
            FROM mod_finance_transaction_links l
            JOIN mod_finance_transactions t ON t.id = l.transaction_id
            GROUP BY l.consolidated_id
        ) prod ON prod.consolidated_id = c.id
        LEFT JOIN (
            SELECT l.consolidated_id, array_agg(DISTINCT s) AS ids,
                   bool_or(src.type = ANY(:doc_types)) AS from_document
            FROM mod_finance_transaction_links l
            JOIN mod_finance_transactions t ON t.id = l.transaction_id,
                 unnest(t.source_inbox_ids) AS s
            -- LEFT: un mensaje borrado no debe hacer desaparecer la procedencia de la fila.
            LEFT JOIN inbox i ON i.id = s
            LEFT JOIN sources src ON src.id = i.source_id
            GROUP BY l.consolidated_id
        ) sib ON sib.consolidated_id = c.id
        WHERE {" AND ".join(where)}
        ORDER BY c.id
        LIMIT :limit
    """
    with connection() as conn:
        rows = conn.execute(text(sql), params).mappings().all()

    items: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["amount"] = float(d["amount"])
        d["source_inbox_ids"] = [int(x) for x in d["source_inbox_ids"]]
        items.append(d)
    next_cursor = items[-1]["id"] if len(items) == limit else None
    _log.info("finance.transactions.listed", user_id=user_id, count=len(items), currency=currency)
    return {"items": items, "next_cursor": next_cursor}


def _rubro_row(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "counterparty": str(r["counterparty"]),
        "category": str(r["category"]),
        "source": str(r["source"]),
        "note": str(r.get("note") or ""),
        "updated_at": r["updated_at"],
    }


@router.get("/rubros", response_model=FinanceRubroList)
async def list_rubros(user_id: UserID) -> dict[str, Any]:
    """Reglas de rubro por contraparte: la palabra del dueño (`user`) o lo que el modelo decidió
    en la reclasificación (`llm`, que el dueño puede pisar)."""
    with connection() as conn:
        rows = rubros.list_rules(conn, user_id)
    return {"items": [_rubro_row(r) for r in rows]}


@router.post("/rubros", response_model=FinanceRubroSetOut)
async def set_rubro(user_id: UserID, body: FinanceRubroSet) -> dict[str, Any]:
    """«Este comercio es comida»: guarda la regla y la aplica a TODO lo de esa contraparte,
    pasado y futuro. Devuelve cuántos pagos cambiaron."""
    try:
        with connection() as conn:
            rule = rubros.set_rule(conn, user_id, body.counterparty, body.category, note=body.note)
            assert rule is not None
            applied = rubros.apply_rule(conn, user_id, body.counterparty, body.category)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    _log.info(
        "finance.rubro.set",
        user_id=user_id,
        counterparty=body.counterparty,
        category=body.category,
        applied=applied,
    )
    return {"rule": _rubro_row(rule), "applied": applied}


@router.post("/rubros/remove")
async def remove_rubro(user_id: UserID, body: FinanceRubroRemove) -> dict[str, Any]:
    """Quita la regla. Lo ya clasificado no se toca: la regla dejaba de mandar hacia adelante."""
    with connection() as conn:
        ok = rubros.remove_rule(conn, user_id, body.counterparty)
    return {"removed": ok}
