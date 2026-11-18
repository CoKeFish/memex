import json
from datetime import date, datetime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from memex.api.auth import current_user_id
from memex.api.coverage_helpers import clip_date_spans, merge_date_spans, merge_day_buckets
from memex.api.schemas import (
    ClassificationInfo,
    ClassifyRequest,
    CoverageOut,
    ExtractResponse,
    FeedbackInfo,
    FeedbackRequest,
    InboxList,
    InboxNeighbors,
    InboxOrigen,
    InboxRow,
    InboxStats,
    InboxWindow,
    ProcessResponse,
    RefetchResponse,
    RelevanceMarkInfo,
    RelevanceMarkRequest,
    ReprocessRequest,
    ReprocessResponse,
    StatsBySource,
    SummarizeResponse,
)
from memex.classifier.rules import classify
from memex.core.cursors import summarize_cursor
from memex.core.feedback import InvalidFeedbackError, get_feedback, record_feedback
from memex.core.relevance_marks import clear_mark, get_mark, set_mark
from memex.db import connection
from memex.logging import bind_request_context, get_logger
from memex.sources import kind_for_type
from memex.version import code_version

router = APIRouter(prefix="/inbox", tags=["inbox"])

UserID = Annotated[int, Depends(current_user_id)]

_log = get_logger("memex.api.inbox")

#: SELECT de "fila de lista" (inbox + tier + avance real del pipeline). Compartido por la lista
#: y por los miembros del lote (/window) para que ambas devuelvan el MISMO shape de fila.
#: `{where}`/`{order}` se interpolan con cláusulas armadas localmente (nunca input del usuario).
_LIST_ROW_SQL = """
    SELECT i.id, i.source_id, i.external_id, i.occurred_at, i.received_at,
           i.payload, i.processed_at, i.process_error, i.attempts,
           c.tier AS _tier, c.metadata AS _cmeta,
           EXISTS (SELECT 1 FROM summary_inbox_links sl
                   WHERE sl.inbox_id = i.id) AS _summarized,
           EXISTS (SELECT 1 FROM module_extractions me
                   WHERE me.inbox_id = i.id) AS _extracted,
           COALESCE(
             (SELECT CASE WHEN rm.is_relevant THEN 'relevant' ELSE 'not_relevant' END
                FROM relevance_marks rm WHERE rm.inbox_id = i.id),
             (SELECT rv.verdict FROM relevance_verdicts rv WHERE rv.inbox_id = i.id)
           ) AS _relevance
    FROM inbox i
    LEFT JOIN classifications c ON c.inbox_id = i.id
    WHERE {where}
    ORDER BY {order}
    LIMIT :limit
"""


def _map_list_row(r: Any) -> dict[str, Any]:
    """Fila cruda del `_LIST_ROW_SQL` → dict con `classification`/`summarized`/`extracted`/
    `relevance_effective` (marca manual > veredicto del gate; None = sin decidir)."""
    d = dict(r)
    tier = d.pop("_tier", None)
    cmeta = d.pop("_cmeta", None)
    d["classification"] = {"tier": tier, "metadata": cmeta} if tier else None
    d["summarized"] = bool(d.pop("_summarized", False))
    d["extracted"] = bool(d.pop("_extracted", False))
    d["relevance_effective"] = d.pop("_relevance", None)
    return d


#: TZ por defecto del bucket de cobertura (cuando el cliente no manda `tz`). El front pasa su TZ
#: activa para que los días del timeline coincidan con su reloj de pared (patrón de metrics.py).
_BUCKET_TZ = "America/Bogota"


def _resolve_tz(tz: str | None) -> str:
    """Valida/resuelve la TZ del bucket. None → `_BUCKET_TZ`; nombre IANA inválido → 422.

    El valor va al SQL como bind param (`:tz` en `AT TIME ZONE`), no es injection; pero un nombre
    inválido reventaría en Postgres, así que se valida acá contra el catálogo IANA (helper copiado
    inline a propósito, como en logs.py/metrics.py).
    """
    if tz is None:
        return _BUCKET_TZ
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"timezone inválida: {tz}") from exc
    return tz


@router.get("", response_model=InboxList)
async def list_inbox(
    user_id: UserID,
    source_id: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    processed: Literal["true", "false", "all"] = "all",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    order: Literal["asc", "recent"] = Query(
        default="asc",
        description="asc = por id ascendente (ingesta); recent = lo más nuevo primero "
        "(occurred_at DESC, id DESC) con cursor keyset — lo que usa el feed de /datos.",
    ),
    cursor: str | None = Query(
        default=None,
        description="Cursor opaco devuelto en `next_cursor` de la página anterior "
        "(asc: último id; recent: '<occurred_at ISO>|<id>').",
    ),
) -> dict[str, Any]:
    where: list[str] = ["i.user_id = :uid"]
    params: dict[str, Any] = {"uid": user_id, "limit": limit}

    if source_id is not None:
        where.append("i.source_id = :sid")
        params["sid"] = source_id
    if since is not None:
        where.append("i.occurred_at >= :since")
        params["since"] = since
    if until is not None:
        where.append("i.occurred_at < :until")
        params["until"] = until
    if processed == "true":
        where.append("i.processed_at IS NOT NULL")
    elif processed == "false":
        where.append("i.processed_at IS NULL")
    # Orden + cursor. `recent` pagina por keyset (occurred_at, id) DESC: estable aunque lleguen
    # filas nuevas mientras el usuario scrollea (un OFFSET las correría) y sin depender de que el
    # id siga al tiempo (un backfill de historia vieja tiene ids ALTOS). El bug que motiva esto: el
    # feed cargaba por id ASC con tope de 2000 filas y, pasado ese tope, lo más NUEVO era lo que
    # quedaba afuera.
    if order == "recent":
        order_sql = "i.occurred_at DESC, i.id DESC"
        if cursor is not None:
            ts_raw, sep, id_raw = cursor.rpartition("|")
            try:
                if not sep:
                    raise ValueError("falta '|'")
                params["cur_ts"] = datetime.fromisoformat(ts_raw)
                params["cur_id"] = int(id_raw)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail=f"cursor inválido para order=recent: {cursor!r}"
                ) from exc
            where.append("(i.occurred_at, i.id) < (:cur_ts, :cur_id)")
    else:
        order_sql = "i.id"
        if cursor is not None:
            try:
                params["cur"] = int(cursor)
            except ValueError as exc:
                raise HTTPException(
                    status_code=422, detail=f"cursor inválido para order=asc: {cursor!r}"
                ) from exc
            where.append("i.id > :cur")

    # Estado para la lista (índices por inbox_id en las 3 tablas):
    #  - classifications: el tier (blacklist/batch/individual) = "en qué filtro entró".
    #  - summary/extraction (EXISTS): avance real del pipeline. `inbox.processed_at` quedó en desuso
    #    (casi nunca se setea), así que el estado se deriva de clasificación + resumen/extracción.
    sql = _LIST_ROW_SQL.format(where=" AND ".join(where), order=order_sql)
    with connection() as conn:
        rows = conn.execute(text(sql), params).mappings().all()
    items = [_map_list_row(r) for r in rows]
    next_cursor: int | str | None = None
    if len(items) == limit:
        last = items[-1]
        next_cursor = (
            f"{last['occurred_at'].isoformat()}|{last['id']}" if order == "recent" else last["id"]
        )
    return {"items": items, "next_cursor": next_cursor}


@router.get("/stats", response_model=InboxStats)
async def stats(user_id: UserID) -> dict[str, Any]:
    with connection() as conn:
        rows = (
            conn.execute(
                text(
                    """
                    SELECT source_id,
                           COUNT(*) AS total,
                           COUNT(*) FILTER (WHERE processed_at IS NULL) AS pending,
                           COUNT(*) FILTER (WHERE process_error IS NOT NULL) AS errored
                    FROM inbox
                    WHERE user_id = :uid
                    GROUP BY source_id
                    ORDER BY source_id
                    """
                ),
                {"uid": user_id},
            )
            .mappings()
            .all()
        )
    sources = {
        r["source_id"]: StatsBySource(total=r["total"], pending=r["pending"], errored=r["errored"])
        for r in rows
    }
    return {"sources": sources}


# NOTA: declarado ANTES de `GET /{inbox_id}` — si quedara después, FastAPI intentaría parsear
# "coverage" como int y la ruta moriría en 422.
@router.get("/coverage", response_model=CoverageOut)
async def inbox_coverage(
    user_id: UserID,
    tz: str | None = None,
    gap_days: Annotated[int, Query(ge=0, le=365)] = 2,
    source_id: int | None = None,
    kind: Literal["email", "chat", "social", "notes", "other"] | None = None,
    since: date | None = None,
    until: date | None = None,
) -> dict[str, Any]:
    """Rangos de FECHAS DE ORIGEN (`occurred_at`) ya ingeridos, por fuente.

    Para el timeline de cobertura del historial: un día (en la tz pedida) está cubierto si tiene
    >= 1 item; días separados por <= `gap_days` se funden en un rango. Las fuentes sin items
    salen como lane vacía (eso también es información: "de acá no hay nada ingerido").

    Además cada lane trae sus tramos BARRIDOS (`swept`): rangos de fechas que un fetch de rango
    o incremental ya recorrió aunque no haya dejado mensajes — distingue "barrí y estaba vacío"
    de "nunca lo intenté". Fuentes: `ingest_swept_ranges` (bitácora durable) + el avance del
    backfill_job vigente (`[range_start, frontier)`, que cubre lo barrido antes de la bitácora).

    `since`/`until` (inclusivos) acotan la ventana del eje: filtran buckets, recortan barridos
    y fijan el dominio EXACTO a la ventana pedida. `cursor` por lane = posición del checkpoint
    incremental ("al día hasta acá"), omitido si cae fuera de la ventana.
    """
    resolved_tz = _resolve_tz(tz)
    if since is not None and until is not None and until < since:
        raise HTTPException(status_code=422, detail="until no puede ser anterior a since")

    src_where = ["user_id = :uid"]
    bucket_where = ["i.user_id = :uid"]
    params: dict[str, Any] = {"uid": user_id}
    if source_id is not None:
        src_where.append("id = :sid")
        bucket_where.append("i.source_id = :sid")
        params["sid"] = source_id
    bucket_params: dict[str, Any] = {**params, "tz": resolved_tz}
    if since is not None:
        bucket_where.append("(i.occurred_at AT TIME ZONE :tz)::date >= :since")
        bucket_params["since"] = since
    if until is not None:
        bucket_where.append("(i.occurred_at AT TIME ZONE :tz)::date <= :until")
        bucket_params["until"] = until

    with connection() as conn:
        src_rows = (
            conn.execute(
                text(
                    "SELECT id, name, type, enabled FROM sources "
                    f"WHERE {' AND '.join(src_where)} ORDER BY id"
                ),
                params,
            )
            .mappings()
            .all()
        )
        # Buckets diarios por fuente; el índice inbox_user_occurred cubre las tres columnas.
        bucket_rows = conn.execute(
            text(
                f"""
                SELECT i.source_id,
                       (i.occurred_at AT TIME ZONE :tz)::date AS day,
                       COUNT(*) AS n
                FROM inbox i
                WHERE {" AND ".join(bucket_where)}
                GROUP BY i.source_id, day
                ORDER BY i.source_id, day
                """
            ),
            bucket_params,
        ).all()
        # Tramos barridos: la bitácora durable + el avance del job vigente (frontera ya recorrida).
        sweep_where = ["user_id = :uid"] + (["source_id = :sid"] if source_id is not None else [])
        swept_rows = conn.execute(
            text(
                "SELECT source_id, range_start, range_end FROM ingest_swept_ranges "
                f"WHERE {' AND '.join(sweep_where)}"
            ),
            params,
        ).all()
        job_rows = conn.execute(
            text(
                "SELECT source_id, range_start, frontier FROM backfill_jobs "
                f"WHERE {' AND '.join(sweep_where)} AND frontier > range_start"
            ),
            params,
        ).all()
        # Cursores incrementales (checkpoints): no tienen user_id propio → JOIN a sources.
        cursor_where = ["s.user_id = :uid"] + (
            ["sc.source_id = :sid"] if source_id is not None else []
        )
        cursor_rows = conn.execute(
            text(
                "SELECT sc.source_id, sc.cursor, sc.updated_at, s.type "
                "FROM source_checkpoints sc JOIN sources s ON s.id = sc.source_id "
                f"WHERE {' AND '.join(cursor_where)}"
            ),
            params,
        ).all()

    buckets_by_source: dict[int, list[tuple[date, int]]] = {}
    for sid, day, n in bucket_rows:
        buckets_by_source.setdefault(sid, []).append((day, n))
    spans_by_source: dict[int, list[tuple[date, date]]] = {}
    for sid, start, end in [*swept_rows, *job_rows]:
        spans_by_source.setdefault(sid, []).append((start, end))
    cursors_by_source: dict[int, dict[str, Any]] = {}
    for sid, cur, updated_at, src_type in cursor_rows:
        cur_day = updated_at.astimezone(ZoneInfo(resolved_tz)).date()
        if (since is not None and cur_day < since) or (until is not None and cur_day > until):
            continue  # marcador fuera de la ventana pedida: se omite
        cursors_by_source[sid] = {
            "at": updated_at,
            "day": cur_day,
            "summary": summarize_cursor(str(src_type), dict(cur)),
        }

    lanes: list[dict[str, Any]] = []
    domain_lo: list[date] = []
    domain_hi: list[date] = []
    for src in src_rows:
        try:
            src_kind = kind_for_type(src["type"]).value
        except KeyError:
            src_kind = "other"  # tipos sin SourceKind registrada (p.ej. seeds viejos)
        if kind is not None and src_kind != kind:
            continue
        ranges = merge_day_buckets(buckets_by_source.get(src["id"], []), gap_days)
        swept = merge_date_spans(clip_date_spans(spans_by_source.get(src["id"], []), since, until))
        cursor_info = cursors_by_source.get(src["id"])
        lanes.append(
            {
                "id": src["id"],
                "label": src["name"],
                "kind": src_kind,
                "enabled": src["enabled"],
                "total": sum(r["count"] for r in ranges),
                "first_day": ranges[0]["start"] if ranges else None,
                "last_day": ranges[-1]["end"] if ranges else None,
                "ranges": ranges,
                "swept": swept,
                "cursor": cursor_info,
            }
        )
        # El dominio del eje abarca items, barridos y cursor (todo es cobertura/estado).
        domain_lo += [r["start"] for r in (ranges[:1] + swept[:1])]
        domain_hi += [r["end"] for r in (ranges[-1:] + swept[-1:])]
        if cursor_info is not None:
            domain_lo.append(cursor_info["day"])
            domain_hi.append(cursor_info["day"])

    return {
        "lanes": lanes,
        # Con ventana pedida el eje ES la ventana (aunque esté vacía); sin ella, los extremos
        # de los datos. Lado pedido a medias: el faltante sale de los datos (o queda None).
        "domain_min": since if since is not None else (min(domain_lo) if domain_lo else None),
        "domain_max": until if until is not None else (max(domain_hi) if domain_hi else None),
        "tz": resolved_tz,
        "gap_days": gap_days,
    }


_FUENTE = {
    "imap": "Correo",
    "outlook": "Outlook",
    "telegram": "Telegram",
    "whatsapp": "WhatsApp",
    "documentos": "Documento",
    "notion": "Notion",
}


def _texto(v: Any) -> str:
    return " ".join(str(v or "").split())


def _remitente(payload: dict[str, Any]) -> str:
    frm = payload.get("from")
    if isinstance(frm, dict):
        return _texto(frm.get("name") or frm.get("email"))
    if isinstance(frm, str):
        return _texto(frm)
    sender = payload.get("sender")
    if isinstance(sender, dict):
        # Un chat: quién lo escribió y en qué grupo («Ana en Vecinos del edificio»).
        quien = _texto(sender.get("display_name") or sender.get("username") or "")
        chat = _texto(payload.get("chat_title") or "")
        if quien and chat and chat != quien:
            return f"{quien} en {chat}"
        return quien or chat
    for k in ("sender_name", "sender", "chat_title", "chat_name", "author"):
        if payload.get(k):
            return _texto(payload[k])
    return ""


def _asunto(payload: dict[str, Any]) -> str:
    if payload.get("subject"):
        return _texto(payload["subject"])[:160]
    for k in ("text", "body_text", "title", "caption"):
        if payload.get(k):
            t = _texto(payload[k])
            return t[:117] + "…" if len(t) > 120 else t
    return ""


def gmail_url(message_id: str, account_email: str | None, thread_id: str | None = None) -> str:
    """El correo EXACTO en Gmail (probado en una cuenta real el 2026-11-17).

    - Con el hilo de Gmail (`thread_id`, el `X-GM-THRID` en hex; ver `ingestors/imap/gmail_ids`)
      la dirección es la que usa la propia web, `#all/<hilo>`, y la conversación se abre de una.
    - Sin él solo queda buscarlo por su Message-ID (`rfc822msgid:`): Gmail muestra una lista de
      resultados con un renglón y hay que tocarlo. Es lo que había para todos hasta ese día.
    - `authuser` elige ESA cuenta entre las sesiones del navegador (`/u/<correo>` daba 404 cuando
      la cuenta no era la principal). Pero si esa cuenta no tiene sesión, Gmail no pide entrar:
      manda a su página de publicidad. Por eso se entra por el selector de cuentas de Google, que
      sigue de largo si la sesión está y, si no, pide iniciarla y después continúa al correo.
    """
    from urllib.parse import quote

    if thread_id:
        vista = f"#all/{quote(thread_id, safe='')}"
    else:
        mid = message_id.strip().strip("<>")
        vista = f"#search/rfc822msgid%3A{quote(mid, safe='')}"
    if not account_email:
        return f"https://mail.google.com/mail/u/0/{vista}"
    correo = quote(account_email, safe="@.")
    destino = f"https://mail.google.com/mail/?authuser={correo}{vista}"
    return (
        "https://accounts.google.com/AccountChooser"
        f"?Email={quote(account_email, safe='')}&continue={quote(destino, safe='')}"
    )


@router.get("/origen", response_model=list[InboxOrigen])
async def origen(
    user_id: UserID, ids: Annotated[str, Query(max_length=2000)]
) -> list[dict[str, Any]]:
    """De dónde salió algo (una tarea, un evento, un pago): cada mensaje en palabras y, si es de
    Gmail, el enlace al correo exacto. `ids` = ids de inbox separados por coma (los
    `source_inbox_ids` que ya traen las filas de cada módulo)."""
    wanted = sorted({int(x) for x in ids.split(",") if x.strip().isdigit()})[:30]
    if not wanted:
        return []
    with connection() as conn:
        rows = (
            conn.execute(
                text(
                    """
                    SELECT i.id, i.occurred_at, i.payload, s.type AS stype,
                           a.provider AS aprov, a.metadata->>'email' AS aemail
                    FROM inbox i
                    JOIN sources s ON s.id = i.source_id
                    LEFT JOIN accounts a ON a.id = s.account_id
                    WHERE i.user_id = :uid AND i.id = ANY(:ids)
                    ORDER BY i.occurred_at, i.id
                    """
                ),
                {"uid": user_id, "ids": wanted},
            )
            .mappings()
            .all()
        )
    out: list[dict[str, Any]] = []
    for r in rows:
        payload = r["payload"] or {}
        stype = str(r["stype"])
        es_gmail = stype == "imap" and r["aprov"] == "google"
        mid = payload.get("message_id")
        out.append(
            {
                "id": int(r["id"]),
                "fuente": "Gmail" if es_gmail else _FUENTE.get(stype, stype.capitalize()),
                "asunto": _asunto(payload),
                "remitente": _remitente(payload),
                "fecha": r["occurred_at"],
                "url_externa": (
                    gmail_url(str(mid or ""), r["aemail"], payload.get("gmail_thrid"))
                    if es_gmail and (mid or payload.get("gmail_thrid"))
                    else None
                ),
            }
        )
    return out


@router.get("/{inbox_id}", response_model=InboxRow)
async def get_inbox(inbox_id: int, user_id: UserID) -> dict[str, Any]:
    with connection() as conn:
        row = (
            conn.execute(
                text(
                    """
                    SELECT i.id, i.source_id, i.external_id, i.occurred_at, i.received_at,
                           i.payload, i.processed_at, i.process_error, i.attempts,
                           c.tier AS _tier, c.metadata AS _cmeta,
                           i.code_version AS _ver_ingested, c.code_version AS _ver_classified,
                           (SELECT v.code_version FROM relevance_verdicts v
                             WHERE v.inbox_id = i.id) AS _ver_relevance,
                           (SELECT e.code_version FROM module_extractions e
                             WHERE e.inbox_id = i.id
                             ORDER BY e.created_at DESC NULLS LAST LIMIT 1) AS _ver_extracted
                    FROM inbox i
                    LEFT JOIN classifications c ON c.inbox_id = i.id
                    WHERE i.id = :id AND i.user_id = :uid
                    """
                ),
                {"id": inbox_id, "uid": user_id},
            )
            .mappings()
            .first()
        )
    if not row:
        raise HTTPException(status_code=404, detail="not found")
    data = dict(row)
    tier = data.pop("_tier", None)
    cmeta = data.pop("_cmeta", None)
    data["classification"] = {"tier": tier, "metadata": cmeta} if tier else None
    # Sello de versión por etapa (memex.version): qué código produjo cada resultado de este mensaje.
    data["versions"] = {
        "ingested": data.pop("_ver_ingested", None),
        "classified": data.pop("_ver_classified", None),
        "relevance": data.pop("_ver_relevance", None),
        "extracted": data.pop("_ver_extracted", None),
    }

    # Resultados de fases posteriores (resumen + extracciones), para el detalle.
    with connection() as conn:
        # `metadata.n` = tamaño real del lote al persistir (el front avisa "resumen del lote · n").
        summary = (
            conn.execute(
                text(
                    """
                    SELECT s.id, s.tier, s.content, s.created_at, s.metadata
                    FROM summaries s
                    JOIN summary_inbox_links sl ON sl.summary_id = s.id
                    WHERE sl.inbox_id = :id AND s.user_id = :uid
                    """
                ),
                {"id": inbox_id, "uid": user_id},
            )
            .mappings()
            .first()
        )
        # Traza de llamadas LLM atribuidas a este mensaje (auditoría/costo por correo).
        llm_calls = (
            conn.execute(
                text(
                    """
                    SELECT request_id, purpose, model, prompt_tokens, completion_tokens,
                           cost_usd, latency_ms, status, error_message, created_at, metadata
                    FROM llm_calls
                    WHERE user_id = :uid AND inbox_id = :id
                    ORDER BY created_at
                    """
                ),
                {"uid": user_id, "id": inbox_id},
            )
            .mappings()
            .all()
        )
        # Adjuntos (media_assets): referencia + estado/texto de OCR. El blob va por /media/{id}.
        media = (
            conn.execute(
                text(
                    """
                    SELECT id, sha256, content_type, filename, extension, size_bytes,
                           ocr_status, ocr_model, ocr_text, ocr_error, ocr_attempts, ocr_done_at
                    FROM media_assets
                    WHERE user_id = :uid AND inbox_id = :id
                    ORDER BY id
                    """
                ),
                {"uid": user_id, "id": inbox_id},
            )
            .mappings()
            .all()
        )
        feedback = get_feedback(conn, inbox_id)
        mark = get_mark(conn, inbox_id)
        # Veredicto del gate (la conclusión de relevancia): join a la regla para mostrar/linkear
        # qué la filtró cuando method='rule'. NULL = pendiente-de-gate (o gate apagado).
        verdict = (
            conn.execute(
                text(
                    """
                    SELECT rv.verdict, rv.method, rv.reason, rv.mode, rv.model, rv.rule_id,
                           rv.created_at, r.effect AS rule_effect,
                           r.sender_kind AS rule_sender_kind, r.sender_value AS rule_sender_value,
                           r.pattern AS rule_pattern, r.match_field AS rule_match_field
                    FROM relevance_verdicts rv
                    LEFT JOIN relevance_gate_rules r ON r.id = rv.rule_id
                    WHERE rv.inbox_id = :id AND rv.user_id = :uid
                    """
                ),
                {"id": inbox_id, "uid": user_id},
            )
            .mappings()
            .first()
        )
    # Extracciones: única fuente = read_extractions (de-hardcodeado, itera el registry). Antes este
    # router duplicaba el SQL por módulo y ya había divergido (le faltaba identidades).
    from memex.modules.orchestrator import read_extractions

    data["summary"] = dict(summary) if summary else None
    data["extraction"] = read_extractions(user_id, inbox_id)
    # Árbol de traza jerárquica (vista en stack); None ⇒ mensaje sin árbol (procesado antes de la
    # traza por lote). Cuelga las llm_calls de ruteo/extracción/OCR del root (reparto cost/N).
    from memex.core.trace import read_trace

    data["trace"] = read_trace(user_id, inbox_id)
    calls = [dict(c) for c in llm_calls]
    data["llm"] = {
        "calls": len(calls),
        "cost_usd": float(sum(float(c["cost_usd"]) for c in calls)),
        "prompt_tokens": sum(int(c["prompt_tokens"]) for c in calls),
        "completion_tokens": sum(int(c["completion_tokens"]) for c in calls),
        "items": [{**c, "cost_usd": float(c["cost_usd"])} for c in calls],
    }
    data["media"] = [dict(m) for m in media]
    data["feedback"] = feedback
    data["relevance"] = mark
    data["relevance_verdict"] = dict(verdict) if verdict else None
    # Relevancia EFECTIVA (marca manual > veredicto), el mismo campo liviano que trae la lista.
    data["relevance_effective"] = (
        ("relevant" if mark["is_relevant"] else "not_relevant")
        if mark
        else (str(verdict["verdict"]) if verdict else None)
    )
    # Fallas de procesamiento de ESTE mensaje (todas, no solo las que cruzaron a `review`): el
    # camino de procesamiento del detalle debe decir «esta etapa falló y por qué».
    with connection() as conn:
        data["failures"] = [
            dict(f)
            for f in conn.execute(
                text(
                    "SELECT stage, status, attempts, last_error, updated_at "
                    "FROM work_item_failures WHERE user_id = :uid AND inbox_id = :id "
                    "ORDER BY updated_at DESC"
                ),
                {"uid": user_id, "id": inbox_id},
            )
            .mappings()
            .all()
        ]
    data["summarized"] = summary is not None
    data["extracted"] = bool(data["extraction"]["done"])
    return data


@router.get("/{inbox_id}/window", response_model=InboxWindow)
async def get_inbox_window(inbox_id: int, user_id: UserID) -> dict[str, Any]:
    """Lote de procesamiento del mensaje: con quiénes se resumió (o se resumiría) junto.

    Solo lectura, sin LLM. La semántica de `mode` vive en `relations.summary.inbox_window`;
    acá solo se hidratan los miembros con el shape de fila de la lista (orden conversacional).
    """
    from memex.relations.summary import inbox_window

    try:
        win = inbox_window(user_id, inbox_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="not found") from None

    member_ids: list[int] = win["member_ids"]
    members: list[dict[str, Any]] = []
    if member_ids:
        sql = _LIST_ROW_SQL.format(
            where="i.user_id = :uid AND i.id = ANY(:iids)", order="i.occurred_at, i.id"
        )
        with connection() as conn:
            rows = (
                conn.execute(
                    text(sql), {"uid": user_id, "iids": member_ids, "limit": len(member_ids)}
                )
                .mappings()
                .all()
            )
        members = [_map_list_row(r) for r in rows]
    return {"mode": win["mode"], "summary_id": win["summary_id"], "members": members}


def _coerce_payload(raw: Any) -> dict[str, Any]:
    return raw if isinstance(raw, dict) else {}


#: Rótulo corto de un mensaje para el tooltip de anterior/siguiente: asunto del correo o el inicio
#: del texto de un chat/post. Solo lectura de columnas JSON; nunca input del usuario.
_NEIGHBOR_LABEL_SQL = (
    "LEFT(COALESCE(NULLIF(i.payload->>'subject', ''), NULLIF(i.payload->>'text', ''), "
    "NULLIF(i.payload->>'body_text', ''), ''), 80)"
)


@router.get("/{inbox_id}/neighbors", response_model=InboxNeighbors)
async def inbox_neighbors(
    inbox_id: int,
    user_id: UserID,
    source_id: int | None = Query(
        default=None, description="Acotar a una fuente (el filtro activo del feed)."
    ),
) -> dict[str, Any]:
    """Anterior (más nuevo) y siguiente (más antiguo) en el MISMO orden del feed de /datos
    (`order=recent`: occurred_at DESC, id DESC). Navegar desde el detalle sin volver a la lista."""
    with connection() as conn:
        cur = (
            conn.execute(
                text("SELECT occurred_at FROM inbox WHERE id = :id AND user_id = :uid"),
                {"id": inbox_id, "uid": user_id},
            )
            .mappings()
            .first()
        )
        if cur is None:
            raise HTTPException(status_code=404, detail="not found")
        params: dict[str, Any] = {"uid": user_id, "id": inbox_id, "ts": cur["occurred_at"]}
        scope = "i.user_id = :uid"
        if source_id is not None:
            scope += " AND i.source_id = :sid"
            params["sid"] = source_id

        def pick(cmp: str, direction: str) -> dict[str, Any] | None:
            r = (
                conn.execute(
                    text(
                        f"SELECT i.id, i.occurred_at, {_NEIGHBOR_LABEL_SQL} AS label FROM inbox i "
                        f"WHERE {scope} AND (i.occurred_at, i.id) {cmp} (:ts, :id) "
                        f"ORDER BY i.occurred_at {direction}, i.id {direction} LIMIT 1"
                    ),
                    params,
                )
                .mappings()
                .first()
            )
            return dict(r) if r else None

        # "prev" = el inmediatamente MÁS NUEVO (arriba en la lista); "next" = el más antiguo.
        return {"prev": pick(">", "ASC"), "next": pick("<", "DESC")}


@router.post("/{inbox_id}/process", response_model=ProcessResponse)
async def process_inbox(inbox_id: int, user_id: UserID) -> dict[str, Any]:
    """Procesa (clasifica) un mensaje puntual de forma determinista — sin LLM.

    Asigna el `tier` (blacklist/batch) según las reglas de `classify()` y lo persiste en
    `classifications` (idempotente por `UNIQUE(inbox_id)`). Si ya estaba clasificado, devuelve
    el tier existente sin re-escribir. Summarize/extract (LLM, por lotes) son otro paso.
    """
    with connection() as conn:
        row = (
            conn.execute(
                text("SELECT payload FROM inbox WHERE id = :id AND user_id = :uid"),
                {"id": inbox_id, "uid": user_id},
            )
            .mappings()
            .first()
        )
        if not row:
            raise HTTPException(status_code=404, detail="not found")
        existing = (
            conn.execute(
                text("SELECT tier, metadata FROM classifications WHERE inbox_id = :id"),
                {"id": inbox_id},
            )
            .mappings()
            .first()
        )
        if existing:
            meta = existing["metadata"] or {}
            reason = str(meta.get("rule", "")) if isinstance(meta, dict) else ""
            return {
                "inbox_id": inbox_id,
                "tier": existing["tier"],
                "reason": reason,
                "classified": False,
                "already": True,
            }
        result = classify(_coerce_payload(row["payload"]))
        conn.execute(
            text(
                """
                INSERT INTO classifications (user_id, inbox_id, tier, metadata, code_version)
                VALUES (:uid, :iid, :tier, CAST(:metadata AS JSONB), :ver)
                ON CONFLICT (inbox_id) DO NOTHING
                """
            ),
            {
                "uid": user_id,
                "iid": inbox_id,
                "ver": code_version(),
                "tier": result.tier,
                "metadata": json.dumps(result.metadata),
            },
        )
    _log.info("inbox.processed", user_id=user_id, inbox_id=inbox_id, tier=result.tier)
    return {
        "inbox_id": inbox_id,
        "tier": result.tier,
        "reason": result.reason,
        "classified": True,
        "already": False,
    }


Scope = Annotated[Literal["individual", "window"], Query()]


@router.post("/{inbox_id}/summarize", response_model=SummarizeResponse)
async def summarize_inbox_endpoint(
    inbox_id: int,
    user_id: UserID,
    scope: Scope = "individual",
    force: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    """Resume (LLM) un mensaje o su ventana. Requiere clasificación previa."""
    from memex.llm import LLMConfigError, LLMError, LLMQuotaError
    from memex.relations.summary import InboxNotClassifiedError, summarize_inbox

    bind_request_context(inbox_id=inbox_id)  # atribuye el costo LLM a este mensaje
    try:
        return await summarize_inbox(user_id, inbox_id, scope=scope, force=force)
    except LookupError as e:
        raise HTTPException(status_code=404, detail="not found") from e
    except InboxNotClassifiedError as e:
        raise HTTPException(status_code=409, detail="clasificá el mensaje primero") from e
    except LLMConfigError as e:
        raise HTTPException(status_code=422, detail="LLM no configurado (DEEPSEEK_API_KEY)") from e
    except LLMQuotaError as e:
        raise HTTPException(status_code=402, detail="saldo LLM agotado") from e
    except LLMError as e:
        raise HTTPException(status_code=502, detail=f"error de LLM: {e}") from e


@router.post("/{inbox_id}/extract", response_model=ExtractResponse)
async def extract_inbox_endpoint(
    inbox_id: int,
    user_id: UserID,
    scope: Scope = "individual",
    force: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    """Extrae (módulos finance/calendar, LLM) sobre un mensaje o su ventana. Requiere clasificar."""
    from memex.llm import LLMConfigError, LLMError, LLMQuotaError
    from memex.modules.orchestrator import InboxNotClassifiedError, extract_inbox

    bind_request_context(inbox_id=inbox_id)  # atribuye el costo LLM a este mensaje
    try:
        return await extract_inbox(user_id, inbox_id, scope=scope, force=force)
    except LookupError as e:
        raise HTTPException(status_code=404, detail="not found") from e
    except InboxNotClassifiedError as e:
        raise HTTPException(status_code=409, detail="clasificá el mensaje primero") from e
    except LLMConfigError as e:
        raise HTTPException(status_code=422, detail="LLM no configurado (DEEPSEEK_API_KEY)") from e
    except LLMQuotaError as e:
        raise HTTPException(status_code=402, detail="saldo LLM agotado") from e
    except LLMError as e:
        raise HTTPException(status_code=502, detail=f"error de LLM: {e}") from e


@router.post("/{inbox_id}/reprocess", response_model=ReprocessResponse)
async def reprocess_inbox_endpoint(
    inbox_id: int, user_id: UserID, body: ReprocessRequest
) -> dict[str, Any]:
    """Re-aplica etapas (media/ocr/classify/summarize/extract) a UN mensaje.

    Síncrono y best-effort por etapa: cada una se corre en orden de dependencia y su resultado (o
    error) viaja en `results[<stage>]`. Los lotes van por el CLI `memex-reprocess`. `modules`
    acota `extract` a esos módulos (los demás no se olvidan ni se esperan).
    """
    from memex.reprocess import reprocess

    with connection() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM inbox WHERE id = :id AND user_id = :uid"),
            {"id": inbox_id, "uid": user_id},
        ).scalar()
    if not exists:
        raise HTTPException(status_code=404, detail="not found")

    bind_request_context(inbox_id=inbox_id)  # atribuye el costo LLM/OCR a este mensaje
    try:
        return await reprocess(
            user_id,
            stages=body.stages,
            targets=[inbox_id],
            force=body.force,
            modules=body.modules,
        )
    except ValueError as e:  # stages o módulos inválidos
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/gmail-hilos", response_model=dict[str, int])
async def gmail_hilos(user_id: UserID) -> dict[str, int]:
    """Le pone el hilo de Gmail a los correos ya guardados que no lo tienen, para que «Abrir en
    Gmail» abra el correo y no una búsqueda. Los correos nuevos ya lo traen desde la ingesta; esto
    es para los de antes. No cuesta (no usa modelo): le pregunta a Gmail por IMAP, en tandas.
    Devuelve cuántos faltaban, cuántos quedaron, cuántos no tienen hilo (ya no están en la cuenta)
    y cuántos son de una carpeta que cambió."""
    from starlette.concurrency import run_in_threadpool

    from memex.gmail_hilos import backfill

    try:
        res: dict[str, int] = await run_in_threadpool(backfill, user_id)
    except Exception as e:  # la cuenta sin acceso (token vencido), la red
        raise HTTPException(status_code=502, detail=f"no se pudo consultar Gmail: {e}") from e
    _log.info("inbox.gmail_hilos", user_id=user_id, **res)
    return res


#: Causa del refetch → HTTP. Lo demás (fallas de la fuente) es 502.
_REFETCH_STATUS = {
    "not_found": 404,
    "gone": 404,
    "unsupported": 422,
    "bad_external_id": 422,
    "mismatch": 409,
}


@router.post("/{inbox_id}/refetch", response_model=RefetchResponse)
async def refetch_inbox_endpoint(inbox_id: int, user_id: UserID) -> dict[str, Any]:
    """Vuelve a traer ESTE mensaje desde su fuente (IMAP, por UID) y reemplaza `payload` con el
    parser actual. Repara lo ya ingerido cuando el parser mejora; NO re-corre etapas (después, si
    el cuerpo cambió: `reprocess`). Solo fuentes imap."""
    from starlette.concurrency import run_in_threadpool

    from memex.refetch import RefetchError, refetch_inbox

    try:
        res = await run_in_threadpool(refetch_inbox, user_id, inbox_id)
    except RefetchError as e:
        raise HTTPException(status_code=_REFETCH_STATUS.get(e.code, 502), detail=str(e)) from e
    _log.info("inbox.refetch", user_id=user_id, inbox_id=inbox_id, changed=res.changed)
    return res.as_dict()


@router.post("/{inbox_id}/feedback", response_model=FeedbackInfo)
async def feedback_inbox_endpoint(
    inbox_id: int, user_id: UserID, body: FeedbackRequest
) -> dict[str, Any]:
    """Registra feedback rápido del usuario sobre un mensaje (SOLO captura — no corrige nada).

    Guarda las categorías + nota y un snapshot de lo observado (tier/remitente/asunto/adjuntos) para
    que el feedback sea autocontenido al evaluar/calibrar después. Upsert: re-reportar reemplaza.
    """
    try:
        with connection() as conn:
            row = (
                conn.execute(
                    text(
                        """
                        SELECT i.payload->>'subject' AS subject,
                               i.payload->'from'->>'email' AS from_email,
                               c.tier AS tier,
                               EXISTS (SELECT 1 FROM media_assets m WHERE m.inbox_id = i.id)
                                   AS has_media
                        FROM inbox i
                        LEFT JOIN classifications c ON c.inbox_id = i.id
                        WHERE i.id = :id AND i.user_id = :uid
                        """
                    ),
                    {"id": inbox_id, "uid": user_id},
                )
                .mappings()
                .first()
            )
            if not row:
                raise HTTPException(status_code=404, detail="not found")
            snapshot = {
                "tier": row["tier"],
                "from_email": row["from_email"],
                "subject": row["subject"],
                "has_media": bool(row["has_media"]),
            }
            return record_feedback(
                conn,
                user_id=user_id,
                inbox_id=inbox_id,
                kinds=body.kinds,
                note=body.note,
                metadata=snapshot,
            )
    except InvalidFeedbackError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/{inbox_id}/relevance", response_model=RelevanceMarkInfo)
async def set_relevance_endpoint(
    inbox_id: int, user_id: UserID, body: RelevanceMarkRequest
) -> dict[str, Any]:
    """Marca manual de relevancia de un mensaje (override por-mensaje; `is_relevant=False` = ruido).

    Captura, no acción: alimenta la métrica (gana sobre la heurística para ESE mensaje),
    NO toca filtros ni clasificación. Marcar uno NO condena a todo el remitente. Upsert por mensaje.
    """
    with connection() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM inbox WHERE id = :id AND user_id = :uid"),
            {"id": inbox_id, "uid": user_id},
        ).scalar()
        if not exists:
            raise HTTPException(status_code=404, detail="not found")
        row = set_mark(
            conn,
            user_id=user_id,
            inbox_id=inbox_id,
            is_relevant=body.is_relevant,
            reason=body.reason,
        )
    _log.info(
        "inbox.relevance.mark", user_id=user_id, inbox_id=inbox_id, is_relevant=body.is_relevant
    )
    return row


@router.delete("/{inbox_id}/relevance", status_code=204)
async def clear_relevance_endpoint(inbox_id: int, user_id: UserID) -> None:
    """Borra la marca manual de relevancia (vuelve a la heurística). 404 si no existía."""
    with connection() as conn:
        ok = clear_mark(conn, user_id=user_id, inbox_id=inbox_id)
    if not ok:
        raise HTTPException(status_code=404, detail="sin marca")


@router.post("/{inbox_id}/classification", response_model=ClassificationInfo)
async def set_classification_endpoint(
    inbox_id: int, user_id: UserID, body: ClassifyRequest
) -> dict[str, Any]:
    """Override MANUAL del tier de un mensaje, aplicado ya (blacklist/batch/individual).

    Marca la clasificación como `manual` (guarda el tier previo en `metadata.prev_tier`). El worker
    determinista no la pisa (inserta solo si falta); un re-clasificar con `force` sí la recalcula.
    """
    meta: dict[str, Any] = {"rule": "manual", "manual": True, "by": "user"}
    with connection() as conn:
        prev = (
            conn.execute(
                text(
                    "SELECT c.tier FROM inbox i LEFT JOIN classifications c ON c.inbox_id = i.id "
                    "WHERE i.id = :id AND i.user_id = :uid"
                ),
                {"id": inbox_id, "uid": user_id},
            )
            .mappings()
            .first()
        )
        if prev is None:
            raise HTTPException(status_code=404, detail="not found")
        if prev["tier"] is not None:
            meta["prev_tier"] = prev["tier"]
        conn.execute(
            text(
                """
                INSERT INTO classifications (user_id, inbox_id, tier, metadata, code_version)
                VALUES (:uid, :iid, :tier, CAST(:meta AS JSONB), :ver)
                ON CONFLICT (inbox_id) DO UPDATE
                    SET tier = EXCLUDED.tier, metadata = EXCLUDED.metadata,
                        code_version = EXCLUDED.code_version
                """
            ),
            {
                "uid": user_id,
                "iid": inbox_id,
                "tier": body.tier,
                "meta": json.dumps(meta),
                "ver": code_version(),
            },
        )
    _log.info("inbox.classification.manual", user_id=user_id, inbox_id=inbox_id, tier=body.tier)
    return {"tier": body.tier, "metadata": meta}
