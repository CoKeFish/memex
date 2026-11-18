"""Router del dominio `calendar` para el dashboard.

Expone la capa que la vista `/calendario` necesita: la capa consolidada
(`mod_calendar_consolidated` + sus miembros crudos vía `event_links`), los pares de dedup, los
conflictos pendientes, las corridas de sync, las cuentas de proveedor y la SALUD de la
sincronización (`/sync-health`, compartida con el CLI `sync-status`). Calca el patrón de
`finance.py`: `connection()` + SQL crudo + `.mappings()`, paginación por cursor, coerción
NUMERIC→float, scoping por `user_id`. Única mutación: POST `/accounts/{id}/sync` («Sincronizar
ahora»: pull + consolidación in-process, sin LLM ni push — patrón POST /sources/{id}/fetch).
Necesita las env vars de OAuth en el proceso del API (mismo gotcha que el botón de reproceso).

NO expone secretos: de las cuentas de proveedor solo cruza `token_path_env` (el NOMBRE de la env
var, ADR-001) y un booleano `sync_token_present`, nunca el token/cursor.
"""

import asyncio
from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.api.auth import current_user_id
from memex.api.schemas import (
    CalendarConflictList,
    CalendarDedupList,
    CalendarEventCreate,
    CalendarEventCreated,
    CalendarEventEstado,
    CalendarEventFusion,
    CalendarEventList,
    CalendarEventPatch,
    CalendarEventRemoved,
    CalendarProviderAccountList,
    CalendarSettings,
    CalendarSettingsPatch,
    CalendarSyncHealth,
    CalendarSyncNowResponse,
    CalendarSyncRunList,
)
from memex.assistant import turnos
from memex.core.localtime import local_today
from memex.core.origen import origen_de
from memex.db import connection
from memex.documentos.enlaces import MAX_POR_MENSAJE, enlaces, ordenar
from memex.geo.client import GeoPoint
from memex.logging import get_logger
from memex.modules.calendar.consolidate import run_consolidation
from memex.modules.calendar.health import sync_health
from memex.modules.calendar.itinerario import elegir
from memex.modules.calendar.manual import (
    EventChanges,
    ManualEventError,
    add_event,
    cancel_instance,
    fusionar_eventos,
    remove_event,
    set_commitment_level,
    update_event,
    update_instance,
)
from memex.modules.calendar.providers.base import CalendarProviderError
from memex.modules.calendar.recurrence import (
    describe,
    is_recurring,
    next_occurrences,
    occurrences,
    occurs_on,
)
from memex.modules.calendar.settings import (
    asiste_includes_declined,
    llm_on_past_events,
    set_asiste_includes_declined,
    set_llm_on_past_events,
)
from memex.modules.calendar.sync import run_pull
from memex.modules.calendar.zona import fuera_de_zona, set_zona_radio_km, zona_radio_km
from memex.modules.contract import normalize
from memex.transport.config import TransportConfig
from memex.transport.plan import home_anchor

router = APIRouter(prefix="/calendar", tags=["calendar"])

#: Horizonte de expansión de maestros recurrentes para el dashboard (vista mensual/agenda).
_OCC_PAST = timedelta(days=60)
_OCC_FUTURE = timedelta(days=365)

UserID = Annotated[int, Depends(current_user_id)]

_log = get_logger("memex.api.calendar")


def _enlaces_propios(location: str | None, description: str | None) -> list[dict[str, str]]:
    """Los enlaces que el evento ya trae en su lugar o su descripción (la sala de la reunión)."""
    texto = "\n".join(t for t in (location, description) if t)
    return [e.dict() for e in ordenar(enlaces(texto))][:MAX_POR_MENSAJE]


def _sesiones(members: list[dict[str, Any]], cons: Any) -> list[dict[str, Any]]:
    """Lo que se sabe de CADA DÍA de una serie: el aviso de la sesión de ese día (su nombre, su
    lugar, su detalle, sus enlaces). La serie conserva su nombre; esto lo muestra la agenda en la
    fila de ese día. Es un aviso leído de un mensaje, con fecha en un día en que la serie ocurre
    y mandado a más tardar ese día (uno fechado después es un resumen, no el aviso de la sesión).
    Si hay varios para el mismo día, vale el más reciente. Vacío si el evento no se repite."""
    recurrence = tuple(cons["recurrence"] or ())
    if not is_recurring(recurrence):
        return []
    por_dia: dict[date, dict[str, Any]] = {}
    for m in members:
        if m["m_serie"] or m["origin"] != "extraction" or m["m_status"] == "cancelled":
            continue
        dia, mandado = m["m_on"], m["m_msg_at"]
        if mandado is not None and mandado.date() > dia + timedelta(days=1):
            continue
        if not occurs_on(cons["starts_on"], recurrence, dia, start_time=cons["start_time"]):
            continue
        previo = por_dia.get(dia)
        if previo is None or (mandado is not None and (previo["m_msg_at"] or mandado) <= mandado):
            por_dia[dia] = m
    return [
        {
            "dia": dia,
            "titulo": m["m_title"] or "",
            "lugar": m["m_location"] or "",
            "detalle": m["m_description"] or "",
            "enlaces": _enlaces_propios(m["m_location"], m["m_description"]),
            "mensajes": list(m["source_inbox_ids"] or ()),
        }
        for dia, m in sorted(por_dia.items())
    ]


@router.get("/events", response_model=CalendarEventList)
async def list_events(
    user_id: UserID,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
    cursor: int | None = Query(default=None, description="id > cursor for pagination"),
) -> dict[str, Any]:
    """Eventos consolidados del usuario (`mod_calendar_consolidated`) con sus miembros crudos.

    Es la capa que pintan el calendario mensual, la agenda y el inspector. Cada consolidado trae
    sus eventos crudos (`event_links` → `mod_calendar_events`), de donde se derivan `origins`,
    `member_count` y la prioridad/protección del ganador. El front trae todo paginando por cursor
    (igual que `/finance/transactions`) y filtra por mes en el cliente. Excluye los tombstone
    (`deleted`).
    """
    where: list[str] = ["c.user_id = :uid", "NOT c.deleted"]
    params: dict[str, Any] = {"uid": user_id, "limit": limit}
    if cursor is not None:
        where.append("c.id > :cur")
        params["cur"] = cursor

    # `p` = lugar canónico del catálogo geo (FK c.place_id, BIGINT — no confundir con el
    # geo_place_id TEXT del proveedor); NULL si el lugar no se resolvió o es virtual.
    # `zona_*` = dónde queda, aunque solo se sepa la ciudad: alcanza para saber si es lejos.
    cons_sql = f"""
        SELECT c.id, c.title, c.starts_on, c.ends_on, c.start_time, c.end_time, c.location,
               c.description, c.winner_event_id, c.recurrence, c.series_id,
               c.original_start_on, c.commitment, c.commitment_evidence,
               p.name AS place_name, p.formatted_address AS place_address,
               CASE WHEN p.coarse THEN NULL ELSE p.lat END AS place_lat,
               CASE WHEN p.coarse THEN NULL ELSE p.lng END AS place_lng,
               COALESCE(p.lat, c.geo_lat) AS zona_lat, COALESCE(p.lng, c.geo_lng) AS zona_lng
        FROM mod_calendar_consolidated c
        LEFT JOIN geo_places p ON p.id = c.place_id
        WHERE {" AND ".join(where)}
        ORDER BY c.id
        LIMIT :limit
    """
    with connection() as conn:
        cons_rows = conn.execute(text(cons_sql), params).mappings().all()
        cons_ids = [int(r["id"]) for r in cons_rows]
        members_by_cons: dict[int, list[dict[str, Any]]] = {cid: [] for cid in cons_ids}
        if cons_ids:
            mem_rows = (
                conn.execute(
                    text(
                        """
                        SELECT l.consolidated_id, e.id, e.origin, e.provider, e.source_inbox_ids,
                               e.evidence, e.processing_outcome, e.protected, e.priority_rank,
                               e.metadata->>'origen' AS origen, e.created_at,
                               e.metadata->'hora_local' AS hora_local,
                               e.metadata->'itinerario' AS itinerario, e.starts_on AS m_on,
                               e.start_time AS m_time, e.provider_status AS m_status,
                               e.title AS m_title, e.location AS m_location,
                               e.description AS m_description,
                               cardinality(e.recurrence) > 0 AS m_serie,
                               (SELECT max(i.occurred_at) FROM inbox i
                                 WHERE i.id = ANY(e.source_inbox_ids)) AS m_msg_at
                        FROM mod_calendar_event_links l
                        JOIN mod_calendar_events e ON e.id = l.event_id
                        WHERE l.consolidated_id = ANY(:ids)
                        ORDER BY l.consolidated_id, e.id
                        """
                    ),
                    {"ids": cons_ids},
                )
                .mappings()
                .all()
            )
            for mr in mem_rows:
                members_by_cons[int(mr["consolidated_id"])].append(dict(mr))
        descs = turnos.describir(
            conn,
            user_id,
            {str(m["origen"]) for ms in members_by_cons.values() for m in ms if m["origen"]},
        )
        home = home_anchor(conn, user_id, TransportConfig.from_env().home_name)
        casa = GeoPoint(home.lat, home.lng) if home is not None else None
        radio_km = zona_radio_km(conn, user_id)

    items: list[dict[str, Any]] = []
    today = local_today()
    for r in cons_rows:
        winner_id = r["winner_event_id"]
        members = members_by_cons[int(r["id"])]
        origins: list[str] = []
        for m in members:
            if m["origin"] not in origins:
                origins.append(str(m["origin"]))
        winner = next((m for m in members if m["id"] == winner_id), None)
        protected = bool(winner["protected"]) if winner else any(m["protected"] for m in members)
        priority_rank = (
            int(winner["priority_rank"])
            if winner
            else max((int(m["priority_rank"]) for m in members), default=0)
        )
        items.append(
            {
                "id": int(r["id"]),
                "title": r["title"],
                "starts_on": r["starts_on"],
                "ends_on": r["ends_on"],
                "start_time": r["start_time"],
                "end_time": r["end_time"],
                "location": r["location"],
                "description": r["description"],
                "place_name": r["place_name"],
                "place_address": r["place_address"],
                "place_lat": float(r["place_lat"]) if r["place_lat"] is not None else None,
                "place_lng": float(r["place_lng"]) if r["place_lng"] is not None else None,
                "fuera_de_zona": fuera_de_zona(
                    r["location"] or "",
                    (
                        GeoPoint(float(r["zona_lat"]), float(r["zona_lng"]))
                        if r["zona_lat"] is not None and r["zona_lng"] is not None
                        else None
                    ),
                    casa,
                    radio_km,
                ),
                "member_count": len(members),
                "origins": origins,
                "protected": protected,
                "priority_rank": priority_rank,
                "recurrence": list(r["recurrence"] or ()),
                "recurrence_human": describe(tuple(r["recurrence"] or ())),
                "series_id": r["series_id"],
                "next_occurrences": (
                    next_occurrences(
                        r["starts_on"],
                        tuple(r["recurrence"]),
                        after=local_today(),
                        start_time=r["start_time"],
                    )
                    if is_recurring(tuple(r["recurrence"] or ()))
                    else []
                ),
                "occurrences": (
                    occurrences(
                        r["starts_on"],
                        tuple(r["recurrence"]),
                        window_start=today - _OCC_PAST,
                        window_end=today + _OCC_FUTURE,
                        start_time=r["start_time"],
                    )
                    if is_recurring(tuple(r["recurrence"] or ()))
                    else []
                ),
                "original_start_on": r["original_start_on"],
                "commitment": r["commitment"] or "anuncio",
                "commitment_evidence": r["commitment_evidence"] or "",
                "origen_texto": _origen_evento(members, descs),
                "enlaces": _enlaces_propios(r["location"], r["description"]),
                "sesiones": _sesiones(members, r),
                "hora_local": _hora_local(members, r["starts_on"], r["start_time"]),
                "itinerario": elegir(members, winner_id),
                "members": [
                    {
                        "id": int(m["id"]),
                        "origin": m["origin"],
                        "provider": m["provider"],
                        "source_inbox_ids": list(m["source_inbox_ids"]),
                        "evidence": m["evidence"],
                        "processing_outcome": m["processing_outcome"],
                        "is_winner": m["id"] == winner_id,
                    }
                    for m in members
                ],
            }
        )
    next_cursor = items[-1]["id"] if len(items) == limit else None
    _log.info("calendar.events.listed", user_id=user_id, count=len(items))
    return {"items": items, "next_cursor": next_cursor}


def _lite(prefix: str, r: Any) -> dict[str, Any]:
    """Arma una `CalendarEventLiteRow` desde columnas con alias `{prefix}_*`."""
    return {
        "id": int(r[f"{prefix}_id"]),
        "title": r[f"{prefix}_title"],
        "starts_on": r[f"{prefix}_starts_on"],
        "start_time": r[f"{prefix}_start_time"],
        "location": r[f"{prefix}_location"],
        "origin": r[f"{prefix}_origin"],
        "provider": r[f"{prefix}_provider"],
        "source_inbox_ids": list(r[f"{prefix}_source_inbox_ids"]),
    }


def _hora_local(
    members: list[dict[str, Any]], starts_on: date, start_time: Any
) -> dict[str, str] | None:
    """La hora del LUGAR de un evento fuera de Colombia («22:25 hora de Lisboa»), de un miembro
    vivo con la misma fecha y hora (en Bogotá) que el consolidado. None si es hora de aquí."""
    for m in members:
        if (
            m.get("hora_local")
            and m.get("m_status") != "cancelled"
            and m.get("m_on") == starts_on
            and m.get("m_time") == start_time
        ):
            return dict(m["hora_local"])
    return None


def _origen_evento(members: list[dict[str, Any]], descs: dict[str, str]) -> str:
    """De dónde salió un evento SIN mensaje de origen (con mensaje, «Ver mensaje» ya lo dice):
    lo pidió el asistente, se anotó en la app, se agregó a mano sin rastro o vino de Google."""
    if any(m["source_inbox_ids"] for m in members):
        return ""
    manual = next((m for m in members if m["origin"] == "manual"), None)
    if manual is not None:
        return turnos.texto_origen(manual["origen"], manual["created_at"], descs)
    if members and all(m["origin"] == "provider" for m in members):
        return "Viene de tu Google Calendar"
    return ""


@router.post("/events", response_model=CalendarEventCreated, status_code=201)
async def create_event(body: CalendarEventCreate, user_id: UserID) -> dict[str, Any]:
    """Alta rápida de un evento manual (el «Anotar» de la app): el mismo camino que
    `memex calendario add` (dedup FASE 1 + consolidación)."""
    try:
        with origen_de("app"):
            result = await asyncio.to_thread(
                add_event,
                user_id,
                title=body.title,
                starts_on=body.starts_on,
                start_time=body.start_time,
                end_time=body.end_time,
                location=body.location,
                description=body.description,
                every=body.every,
            )
    except ManualEventError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    ids = result.get("consolidated_ids") or []
    return {
        "consolidated_id": int(ids[0]) if ids else None,
        "title": result.get("title", body.title),
        "recurrence_human": result.get("recurrence_human") or None,
        "possible_duplicate": bool(result.get("dedup_pairs")),
    }


@router.patch("/events/{cons_id}")
async def patch_event(cons_id: int, body: CalendarEventPatch, user_id: UserID) -> dict[str, Any]:
    """Corrige un evento desde la app (el mismo camino que `memex calendario update`): la hora,
    el título, el lugar o el día; de una sola ocurrencia (`instance`) o de toda la serie."""
    changes = EventChanges(
        title=body.title,
        starts_on=body.starts_on,
        start_time=body.start_time,
        end_time=body.end_time,
        location=body.location,
    )
    try:
        if body.instance is not None:
            return await asyncio.to_thread(
                update_instance, user_id, cons_id, body.instance, changes
            )
        return await asyncio.to_thread(update_event, user_id, cons_id, changes, series=body.serie)
    except ManualEventError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/events/{cons_id}/fusionar")
async def fusionar_event(
    cons_id: int, body: CalendarEventFusion, user_id: UserID
) -> dict[str, Any]:
    """«Es el mismo evento»: une dos eventos en uno con las fuentes de los dos, sin juez."""
    try:
        return await asyncio.to_thread(fusionar_eventos, user_id, cons_id, body.otro_id)
    except ManualEventError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/events/{cons_id}/estado")
async def estado_event(cons_id: int, body: CalendarEventEstado, user_id: UserID) -> dict[str, Any]:
    """«Poner en mi agenda» / «sacar de mi agenda» desde la app (el mismo camino que
    `memex calendario estado`): la palabra de la persona; ninguna regla ni juez la pisa."""
    try:
        return await asyncio.to_thread(set_commitment_level, user_id, cons_id, body.estado)
    except ManualEventError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.delete("/events/{cons_id}", response_model=CalendarEventRemoved)
async def delete_event(
    cons_id: int, user_id: UserID, instance: date | None = None, serie: bool = False
) -> dict[str, Any]:
    """Borra el evento (o la serie), o con `instance` cancela solo esa ocurrencia. Definitivo; en
    Google solo se borran las copias que escribió memex."""
    try:
        if instance is not None:
            r = await asyncio.to_thread(cancel_instance, user_id, cons_id, instance)
            return {"title": str(r.get("title", "")), "instances": 1}
        r = await asyncio.to_thread(remove_event, user_id, cons_id, series=serie)
        return {"title": str(r["title"]), "instances": int(r.get("instances", 1))}
    except ManualEventError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/dedup-candidates", response_model=CalendarDedupList)
async def list_dedup_candidates(
    user_id: UserID,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    cursor: int | None = Query(default=None, description="id > cursor for pagination"),
) -> dict[str, Any]:
    """Pares de dedup (`mod_calendar_dedup_candidates`) con sus dos eventos crudos.

    El panel "descartados y fusiones" los muestra: `status` candidate/confirmed/rejected y, si la
    FASE 2 LLM (o una decisión manual) ya corrió, `decided_by`/`confidence`/`rationale`.
    """
    where: list[str] = ["d.user_id = :uid"]
    params: dict[str, Any] = {"uid": user_id, "limit": limit}
    if status is not None:
        where.append("d.status = :status")
        params["status"] = status
    if cursor is not None:
        where.append("d.id > :cur")
        params["cur"] = cursor

    sql = f"""
        SELECT d.id, d.reason, d.score, d.status, d.decided_by, d.confidence, d.rationale,
               d.decided_at,
               a.id AS a_id, a.title AS a_title, a.starts_on AS a_starts_on,
               a.start_time AS a_start_time, a.location AS a_location, a.origin AS a_origin,
               a.provider AS a_provider, a.source_inbox_ids AS a_source_inbox_ids,
               b.id AS b_id, b.title AS b_title, b.starts_on AS b_starts_on,
               b.start_time AS b_start_time, b.location AS b_location, b.origin AS b_origin,
               b.provider AS b_provider, b.source_inbox_ids AS b_source_inbox_ids
        FROM mod_calendar_dedup_candidates d
        JOIN mod_calendar_events a ON a.id = d.event_a_id
        JOIN mod_calendar_events b ON b.id = d.event_b_id
        WHERE {" AND ".join(where)}
        ORDER BY d.id
        LIMIT :limit
    """
    with connection() as conn:
        rows = conn.execute(text(sql), params).mappings().all()

    items: list[dict[str, Any]] = []
    for r in rows:
        items.append(
            {
                "id": int(r["id"]),
                "a": _lite("a", r),
                "b": _lite("b", r),
                "reason": r["reason"],
                "score": float(r["score"]) if r["score"] is not None else None,
                "status": r["status"],
                "decided_by": r["decided_by"],
                "confidence": float(r["confidence"]) if r["confidence"] is not None else None,
                "rationale": r["rationale"],
                "decided_at": r["decided_at"],
            }
        )
    next_cursor = items[-1]["id"] if len(items) == limit else None
    _log.info("calendar.dedup.listed", user_id=user_id, count=len(items))
    return {"items": items, "next_cursor": next_cursor}


def _cons_lite(prefix: str, r: Any) -> dict[str, Any]:
    """Arma una `CalendarConsolidatedLiteRow` desde columnas con alias `{prefix}_*`.

    `priority_rank`/`protected` salen del evento ganador (LEFT JOIN → puede faltar si el ganador
    se borró; caemos a 0/false)."""
    return {
        "id": int(r[f"{prefix}_id"]),
        "title": r[f"{prefix}_title"],
        "starts_on": r[f"{prefix}_starts_on"],
        "ends_on": r[f"{prefix}_ends_on"],
        "start_time": r[f"{prefix}_start_time"],
        "end_time": r[f"{prefix}_end_time"],
        "location": r[f"{prefix}_location"],
        "priority_rank": int(r[f"{prefix}_rank"]) if r[f"{prefix}_rank"] is not None else 0,
        "protected": bool(r[f"{prefix}_protected"]),
    }


def _series_key(series: str | None, title: str, start_time: Any, cons_id: int) -> str:
    """Identidad de serie de un lado del conflicto, en orden de confianza:

    1. `recurring_event_id` de CUALQUIER miembro del consolidado (proveedor o serie local) — la
       señal autoritativa.
    2. Sin serie pero con título: (título normalizado, hora) — colapsa las instancias extraídas
       de correos ("Clase de cálculo" cada jueves 7:00) que no traen id de serie. La misma
       normalización del dedup (`normalize`).
    3. Sin nada: el consolidado es su propia "serie" única (`c<id>`), nunca agrupa.
    """
    if series:
        return series
    title_norm = normalize(title)
    if title_norm:
        return f"t:{title_norm}|{start_time or ''}"
    return f"c{cons_id}"


@router.get("/conflicts", response_model=CalendarConflictList)
async def list_conflicts(
    user_id: UserID,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 2000,
) -> dict[str, Any]:
    """Conflictos AGRUPADOS por par de series recurrentes.

    Dos consolidados distintos de alta importancia que chocan en horario. Las instancias de un
    mismo par de series se colapsan en UN item: `a`/`b` son el representante (la ocurrencia más
    próxima a hoy), `instance_count` cuántas veces se repite, `first_on`/`last_on` el rango. La
    serie de cada lado sale de CUALQUIER miembro del consolidado (no solo del ganador, que puede
    estar borrado o ser de extracción), con fallback por título+hora (`_series_key`). No pagina
    por cursor (los conflictos son pocos); `limit` es el tope de filas crudas a escanear.
    """
    where: list[str] = ["cf.user_id = :uid"]
    params: dict[str, Any] = {"uid": user_id, "limit": limit}
    if status is not None:
        where.append("cf.status = :status")
        params["status"] = status

    sql = f"""
        SELECT cf.id, cf.reason, cf.status, cf.created_at,
               ca.id AS a_id, ca.title AS a_title, ca.starts_on AS a_starts_on,
               ca.ends_on AS a_ends_on, ca.start_time AS a_start_time, ca.end_time AS a_end_time,
               ca.location AS a_location, ea.priority_rank AS a_rank, ea.protected AS a_protected,
               (SELECT e2.recurring_event_id
                  FROM mod_calendar_event_links l2
                  JOIN mod_calendar_events e2 ON e2.id = l2.event_id
                 WHERE l2.consolidated_id = ca.id AND e2.recurring_event_id IS NOT NULL
                 ORDER BY e2.id LIMIT 1) AS a_series,
               cb.id AS b_id, cb.title AS b_title, cb.starts_on AS b_starts_on,
               cb.ends_on AS b_ends_on, cb.start_time AS b_start_time, cb.end_time AS b_end_time,
               cb.location AS b_location, eb.priority_rank AS b_rank, eb.protected AS b_protected,
               (SELECT e2.recurring_event_id
                  FROM mod_calendar_event_links l2
                  JOIN mod_calendar_events e2 ON e2.id = l2.event_id
                 WHERE l2.consolidated_id = cb.id AND e2.recurring_event_id IS NOT NULL
                 ORDER BY e2.id LIMIT 1) AS b_series
        FROM mod_calendar_conflicts cf
        JOIN mod_calendar_consolidated ca ON ca.id = cf.consolidated_a_id
        JOIN mod_calendar_consolidated cb ON cb.id = cf.consolidated_b_id
        LEFT JOIN mod_calendar_events ea ON ea.id = ca.winner_event_id
        LEFT JOIN mod_calendar_events eb ON eb.id = cb.winner_event_id
        WHERE {" AND ".join(where)}
        ORDER BY cf.id
        LIMIT :limit
    """
    with connection() as conn:
        rows = conn.execute(text(sql), params).mappings().all()

    # Agrupar por (par-de-series no ordenado, status). El choque ocurre el mismo día → la fecha del
    # conflicto es `a_starts_on` (== `b_starts_on`).
    groups: dict[tuple[tuple[str, str], str], list[Any]] = {}
    for r in rows:
        a_key = _series_key(r["a_series"], str(r["a_title"]), r["a_start_time"], int(r["a_id"]))
        b_key = _series_key(r["b_series"], str(r["b_title"]), r["b_start_time"], int(r["b_id"]))
        pair = (a_key, b_key) if a_key <= b_key else (b_key, a_key)
        groups.setdefault((pair, str(r["status"])), []).append(r)

    today = local_today()
    items: list[dict[str, Any]] = []
    for grp in groups.values():
        dates = [r["a_starts_on"] for r in grp]
        upcoming = sorted(
            (r for r in grp if r["a_starts_on"] >= today), key=lambda r: r["a_starts_on"]
        )
        rep = upcoming[0] if upcoming else max(grp, key=lambda r: r["a_starts_on"])
        items.append(
            {
                "id": int(rep["id"]),
                "a": _cons_lite("a", rep),
                "b": _cons_lite("b", rep),
                "reason": rep["reason"],
                "status": rep["status"],
                "created_at": rep["created_at"],
                "instance_count": len(grp),
                "recurring": len(grp) > 1,
                "first_on": min(dates),
                "last_on": max(dates),
            }
        )
    items.sort(key=lambda it: (it["first_on"], it["id"]))
    _log.info("calendar.conflicts.listed", user_id=user_id, groups=len(items), raw=len(rows))
    return {"items": items, "next_cursor": None}


@router.get("/sync-runs", response_model=CalendarSyncRunList)
async def list_sync_runs(
    user_id: UserID,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: int | None = Query(default=None, description="id < cursor (orden descendente)"),
) -> dict[str, Any]:
    """Corridas de sync con el proveedor (`mod_calendar_sync_runs`), más recientes primero.

    `account` es la etiqueta legible `'<provider> · <label>'` resuelta por LEFT JOIN a la cuenta
    (la corrida la conserva aunque la cuenta se borre — FK ON DELETE SET NULL)."""
    where: list[str] = ["sr.user_id = :uid"]
    params: dict[str, Any] = {"uid": user_id, "limit": limit}
    if cursor is not None:
        where.append("sr.id < :cur")
        params["cur"] = cursor

    sql = f"""
        SELECT sr.id, sr.direction, sr.pulled, sr.created, sr.modified, sr.deleted, sr.unchanged,
               sr.dedup_pairs, sr.errors, sr.status, sr.started_at, sr.finished_at,
               pa.provider, pa.account_label
        FROM mod_calendar_sync_runs sr
        LEFT JOIN mod_calendar_provider_accounts pa ON pa.id = sr.provider_account_id
        WHERE {" AND ".join(where)}
        ORDER BY sr.id DESC
        LIMIT :limit
    """
    with connection() as conn:
        rows = conn.execute(text(sql), params).mappings().all()

    items: list[dict[str, Any]] = []
    for r in rows:
        if r["provider"] is not None:
            account = f"{r['provider']} · {r['account_label']}"
        else:
            account = "cuenta eliminada"
        items.append(
            {
                "id": int(r["id"]),
                "account": account,
                "direction": r["direction"],
                "pulled": int(r["pulled"]),
                "created": int(r["created"]),
                "modified": int(r["modified"]),
                "deleted": int(r["deleted"]),
                "unchanged": int(r["unchanged"]),
                "dedup_pairs": int(r["dedup_pairs"]),
                "errors": int(r["errors"]),
                "status": r["status"],
                "started_at": r["started_at"],
                "finished_at": r["finished_at"],
            }
        )
    next_cursor = items[-1]["id"] if len(items) == limit else None
    _log.info("calendar.sync_runs.listed", user_id=user_id, count=len(items))
    return {"items": items, "next_cursor": next_cursor}


@router.get("/sync-health", response_model=CalendarSyncHealth)
async def get_sync_health(user_id: UserID) -> dict[str, Any]:
    """¿La sincronización está funcionando? Salud por cuenta + automatización, en llano.

    La arma `memex.modules.calendar.health.sync_health` (la misma fuente que consume el CLI
    `memex calendario sync-status`): última bajada/subida con edad y resultado, estado del cursor,
    y si el scheduler tiene el ciclo de calendar activo."""
    with connection() as conn:
        data = sync_health(conn, user_id)
    _log.info("calendar.sync_health.read", user_id=user_id, overall=data["overall"])
    return data


@router.post("/accounts/{account_id}/sync", response_model=CalendarSyncNowResponse)
async def sync_account_now(account_id: int, user_id: UserID) -> dict[str, Any]:
    """«Sincronizar ahora»: pull (ingress) de la cuenta + consolidación, in-process.

    SIN dedup FASE 2 (LLM), SIN merge y SIN push: barato y predecible. Los fallos del proveedor
    (token vencido, red) salen como 502 con mensaje en llano. Requiere las env vars de OAuth en
    el proceso del API."""
    with connection() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM mod_calendar_provider_accounts WHERE id = :id AND user_id = :uid"),
            {"id": account_id, "uid": user_id},
        ).first()
    if exists is None:
        raise HTTPException(status_code=404, detail="cuenta de calendario inexistente")

    try:
        stats = await run_pull(user_id, account_id)
    except CalendarProviderError as e:
        _log.error("calendar.sync_now.provider_error", account_id=account_id, msg=str(e))
        raise HTTPException(
            status_code=502, detail=f"No se pudo sincronizar con el proveedor: {e}"
        ) from e
    except Exception as e:  # token ilegible / config rota → mensaje accionable, no traceback
        _log.error("calendar.sync_now.failed", account_id=account_id, error=str(e))
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo sincronizar (¿OAuth configurado en el proceso del API?): {e}",
        ) from e
    cons_stats = await asyncio.to_thread(run_consolidation, user_id)
    _log.info(
        "calendar.sync_now.done",
        user_id=user_id,
        account_id=account_id,
        pulled=stats.pulled,
        created=stats.created,
        errors=stats.errors,
        orphans=cons_stats.orphans,
    )
    return {
        "pulled": stats.pulled,
        "created": stats.created,
        "modified": stats.modified,
        "deleted": stats.deleted,
        "unchanged": stats.unchanged,
        "dedup_pairs": stats.dedup_pairs,
        "errors": stats.errors,
        "groups": cons_stats.groups,
        "orphans": cons_stats.orphans,
        "status": "error" if stats.errors else "ok",
    }


def _calendar_settings(conn: Connection, user_id: int) -> dict[str, Any]:
    return {
        "llm_on_past_events": llm_on_past_events(conn, user_id),
        "asiste_includes_declined": asiste_includes_declined(conn, user_id),
        "zona_radio_km": zona_radio_km(conn, user_id),
    }


@router.get("/settings", response_model=CalendarSettings)
async def get_calendar_settings(user_id: UserID) -> dict[str, Any]:
    """Perillas del módulo calendar (LLM en eventos pasados; `declined` cuenta como asiste o no;
    hasta dónde llega «mi zona»)."""
    with connection() as conn:
        return _calendar_settings(conn, user_id)


@router.patch("/settings", response_model=CalendarSettings)
async def patch_calendar_settings(body: CalendarSettingsPatch, user_id: UserID) -> dict[str, Any]:
    """Setea las perillas PRESENTES en `module_settings.config` (PATCH parcial; un `None` no toca la
    suya). `llm_on_past_events` la leen dedup FASE 2 / merge; `asiste_includes_declined`, el tejedor
    del grafo; `zona_radio_km`, el listado de eventos (`fuera_de_zona`). Devuelve el estado
    resultante de todas."""
    with connection() as conn:
        if body.llm_on_past_events is not None:
            set_llm_on_past_events(conn, user_id, body.llm_on_past_events)
        if body.asiste_includes_declined is not None:
            set_asiste_includes_declined(conn, user_id, body.asiste_includes_declined)
        if body.zona_radio_km is not None:
            set_zona_radio_km(conn, user_id, body.zona_radio_km)
        current = _calendar_settings(conn, user_id)
    _log.info("calendar.settings.patched", user_id=user_id, **current)
    return current


@router.get("/provider-accounts", response_model=CalendarProviderAccountList)
async def list_provider_accounts(user_id: UserID) -> dict[str, Any]:
    """Cuentas de proveedor de calendario (`mod_calendar_provider_accounts`).

    Sin secretos: `token_path_env` es el NOMBRE de la env var del token (ADR-001) y
    `sync_token_present` solo indica si hay cursor delta. El front deriva el `tokenState`.
    """
    sql = """
        SELECT id, provider, account_label, calendar_id, last_sync_at, token_path_env,
               enabled, write_back, (sync_token IS NOT NULL) AS sync_token_present,
               push_commitments, push_past_days, account_id
        FROM mod_calendar_provider_accounts
        WHERE user_id = :uid
        ORDER BY id
    """
    with connection() as conn:
        rows = conn.execute(text(sql), {"uid": user_id}).mappings().all()
    items = [dict(r) for r in rows]
    _log.info("calendar.provider_accounts.listed", user_id=user_id, count=len(items))
    return {"items": items}
