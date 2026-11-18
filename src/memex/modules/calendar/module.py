"""`CalendarModule` — extractor de FECHAS/EVENTOS + dominio consolidado (ADR-015 §4, §11).

Es el segundo módulo (después de finance) y ejercita lo que finance no tocó:
- capacidad `provide_domain`: es single-writer de `mod_calendar_events` (el handle de lectura
  vive en `memex.modules.calendar.domain`);
- dedup determinista FASE 1 dentro de `persist`: tras insertar los eventos del lote, compara
  (nuevos entre sí + nuevos contra existentes del user en la ventana de fechas) con la pura
  `mark_duplicates` y registra los pares candidatos en `mod_calendar_dedup_candidates`. Todo en
  `ctx.conn` (la tx que abre el orquestador) → eventos + pares + cursor son atómicos. NUNCA
  fusiona ni borra: los eventos coexisten. La FASE 2 (LLM por par ambiguo) se difiere.
- segunda verificación (`CAP_VERIFY`, `verify.py`): en la fase de extracción, un evento cuya
  fecha queda a ≥ 9 meses de la recepción del mensaje va a un juez atómico (keep/fix/discard);
  una corrección viaja en `item.verification` y `persist` la cuelga de la entidad en la traza.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import TYPE_CHECKING, Any, ClassVar

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.core.localtime import LOCAL_TZ, normalize_tz, parse_tz, to_local_wallclock
from memex.core.source import HealthResult, SourceKind
from memex.logging import get_logger
from memex.modules.calendar.cambios import late_arrivals, supersede
from memex.modules.calendar.dedup import DedupPair, DedupRow, mark_duplicates, series_time_sql
from memex.modules.calendar.domain import CalendarDomainReader
from memex.modules.calendar.itinerario import normalizar
from memex.modules.calendar.prompt import CALENDAR_SYSTEM_PROMPT
from memex.modules.calendar.propuestas import drop_chat_proposals
from memex.modules.calendar.recurrence import SERIES_PREFIX
from memex.modules.calendar.schema import CANCELADO, NUEVO, CalendarEventItem
from memex.modules.calendar.verify import verify_dates
from memex.modules.contract import (
    CAP_EXTRACT,
    CAP_PROVIDE_DOMAIN,
    CAP_VERIFY,
    ExtractionItem,
    ModuleContext,
    VerifyContext,
    VerifyOutcome,
)
from memex.modules.dedup import forget_inbox_rows

if TYPE_CHECKING:
    from memex.core.trace import TraceNode

_log = get_logger("memex.modules.calendar")

#: Margen de fechas alrededor del lote para traer existentes comparables en el dedup.
_DEDUP_DATE_MARGIN = timedelta(days=1)


def _to_local(e: CalendarEventItem) -> CalendarEventItem:
    """Si el evento trae zona (`tz`, y `end_tz` para la llegada) y hora, convierte fecha+hora a la
    hora LOCAL del usuario (lo guardado es naive-local: así se compara, ordena y avisa). Lo que
    dice el mensaje en la hora del LUGAR queda en `hora_local` cuando es otra zona: la agenda de
    un viaje muestra «22:25 hora de Lisboa», no las 17:25 de Bogotá. Sin `tz` o sin hora, queda
    igual. `ends_on` sin `end_time` no se toca (un multi-día no cambia de días por la zona)."""
    zone = parse_tz(e.tz)
    if zone is None or e.start_time is None:
        return e
    end_zone = parse_tz(e.end_tz) or zone
    starts_on, start_time = to_local_wallclock(e.starts_on, e.start_time, zone)
    upd: dict[str, object] = {
        "starts_on": starts_on,
        "start_time": start_time,
        "tz": None,
        "end_tz": None,
    }
    local: dict[str, str] = {}
    if _otra_zona(e.starts_on, e.start_time, zone):
        local.update(
            tz=normalize_tz(e.tz) or "",
            inicio=e.start_time.strftime("%H:%M"),
            dia_inicio=e.starts_on.isoformat(),
        )
    if e.end_time is not None:
        end_day = e.ends_on or e.starts_on
        # Llegada «al día siguiente» sin fecha de fin (Bogotá 07:45 → Madrid 00:20): si el fin
        # quedaría antes del inicio, es el día siguiente.
        start_at = datetime.combine(e.starts_on, e.start_time, tzinfo=zone)
        if datetime.combine(end_day, e.end_time, tzinfo=end_zone) <= start_at:
            end_day = end_day + timedelta(days=1)
        ends_on, end_time = to_local_wallclock(end_day, e.end_time, end_zone)
        upd["end_time"] = end_time
        upd["ends_on"] = ends_on if ends_on != starts_on else None
        if _otra_zona(end_day, e.end_time, end_zone):
            local.update(
                end_tz=normalize_tz(e.end_tz) or normalize_tz(e.tz) or "",
                fin=e.end_time.strftime("%H:%M"),
                dia_fin=end_day.isoformat(),
            )
    if local:
        upd["hora_local"] = local
    return e.model_copy(update=upd)


def _otra_zona(d: date, t: time, zone: tzinfo) -> bool:
    """¿Esa hora, en esa zona, es otra hora en la del usuario? («hora de Colombia» no lo es.)"""
    instant = datetime.combine(d, t, tzinfo=zone)
    return instant.utcoffset() != instant.astimezone(LOCAL_TZ).utcoffset()


#: El hilo de origen de un evento, para el dedup FASE 1 (`DedupRow.context`): «fuente:chat» del
#: primer mensaje de procedencia si es un chat; '' si no (correo, documento, proveedor).
_CONTEXT_SQL = (
    "(SELECT CASE WHEN i.payload ? 'chat_id' "
    "THEN i.source_id::text || ':' || (i.payload->>'chat_id') ELSE '' END "
    "FROM inbox i WHERE i.id = e.source_inbox_ids[1])"
)


def _context_of(conn: Connection, inbox_ids: Sequence[int]) -> str:
    if not inbox_ids:
        return ""
    val = conn.execute(
        text(
            "SELECT CASE WHEN payload ? 'chat_id' "
            "THEN source_id::text || ':' || (payload->>'chat_id') ELSE '' END "
            "FROM inbox WHERE id = :id"
        ),
        {"id": int(inbox_ids[0])},
    ).scalar()
    return str(val or "")


def _metadata(e: CalendarEventItem) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if e.hora_local:
        meta["hora_local"] = e.hora_local
    pasos = normalizar(list(e.itinerario))
    if pasos:
        meta["itinerario"] = pasos
    return meta


def _insert_events(
    conn: Connection, user_id: int, events: Sequence[CalendarEventItem]
) -> list[DedupRow]:
    """Inserta los eventos y devuelve un `DedupRow` por cada uno (con su `id` recién asignado)."""
    rows: list[DedupRow] = []
    for e in events:
        event_id = conn.execute(
            text(
                """
                INSERT INTO mod_calendar_events
                  (user_id, source_inbox_ids, title, starts_on, ends_on,
                   start_time, end_time, location, description, evidence, recurrence,
                   recurring_event_id, commitment, commitment_evidence, commitment_source,
                   metadata)
                VALUES
                  (:uid, :ids, :title, :starts_on, :ends_on,
                   :start_time, :end_time, :location, :description, :evidence,
                   :recurrence, :series, :commitment, :commitment_evidence, 'extraction',
                   CAST(:metadata AS jsonb))
                RETURNING id
                """
            ),
            {
                "uid": user_id,
                "recurrence": list(e.recurrence_lines()),
                "series": f"{SERIES_PREFIX}{uuid.uuid4()}" if e.recurrence_lines() else None,
                "commitment": e.commitment,
                "commitment_evidence": e.commitment_evidence[:300],
                "ids": list(e.source_inbox_ids),
                "title": e.title,
                "starts_on": e.starts_on,
                "ends_on": e.ends_on,
                "start_time": e.start_time,
                "end_time": e.end_time,
                "location": e.location,
                "description": e.description,
                "evidence": e.evidence,
                "metadata": json.dumps(_metadata(e)),
            },
        ).scalar_one()
        rows.append(
            DedupRow(
                event_id=int(event_id),
                title=e.title,
                location=e.location,
                starts_on=e.starts_on,
                ends_on=e.ends_on,
                start_time=e.start_time,
                end_time=e.end_time,
                recurrence=e.recurrence_lines(),
                context=_context_of(conn, e.source_inbox_ids),
            )
        )
    return rows


def _existing_rows(conn: Connection, user_id: int, new_rows: list[DedupRow]) -> list[DedupRow]:
    """Eventos ya persistidos del user comparables con el lote (ventana de fechas ± margen),
    excluyendo los recién insertados."""
    new_ids = [r.event_id for r in new_rows]
    starts = [r.starts_on for r in new_rows]
    lo = min(starts) - _DEDUP_DATE_MARGIN
    hi = max(starts) + _DEDUP_DATE_MARGIN
    rows = (
        conn.execute(
            text(
                f"""
                SELECT e.id, e.title, e.location, e.starts_on, e.ends_on,
                       {series_time_sql("e", "start_time")} AS start_time,
                       {series_time_sql("e", "end_time")} AS end_time,
                       e.recurrence, e.commitment, {_CONTEXT_SQL} AS context
                FROM mod_calendar_events e
                WHERE e.user_id = :uid
                  AND (e.starts_on BETWEEN :lo AND :hi
                       OR (e.ends_on IS NOT NULL AND e.ends_on BETWEEN :lo AND :hi)
                       OR cardinality(e.recurrence) > 0)
                  AND NOT (e.id = ANY(:new_ids))
                """
            ),
            {"uid": user_id, "lo": lo, "hi": hi, "new_ids": new_ids},
        )
        .mappings()
        .all()
    )
    return [_dedup_row(r) for r in rows]


def _dedup_row(r: Any) -> DedupRow:
    """Una fila de `mod_calendar_events` (con `context` y `commitment`) lista para comparar."""
    return DedupRow(
        event_id=int(r["id"]),
        title=str(r["title"]),
        location=str(r["location"]),
        starts_on=r["starts_on"],
        ends_on=r["ends_on"],
        start_time=r["start_time"],
        end_time=r["end_time"],
        recurrence=tuple(r["recurrence"] or ()),
        context=str(r["context"] or ""),
        commitment=str(r["commitment"] or ""),
    )


def _with_commitment(conn: Connection, rows: list[DedupRow]) -> list[DedupRow]:
    """Los eventos NUEVOS llegan armados por quien los insertó (extracción, proveedor, a mano,
    otro módulo), cada uno a su manera y sin el estado. Se lee de la tabla, acá, en el único punto
    por el que pasan todos: así la regla de «dos cosas propias a la misma hora» vale para
    cualquier vía de entrada, también para las que se agreguen después."""
    if not rows:
        return rows
    got = {
        int(i): str(c or "")
        for i, c in conn.execute(
            text("SELECT id, commitment FROM mod_calendar_events WHERE id = ANY(:ids)"),
            {"ids": [r.event_id for r in rows]},
        )
    }
    return [replace(r, commitment=got.get(r.event_id, r.commitment)) for r in rows]


def _mark_processed(conn: Connection, new_event_ids: list[int], in_pair: set[int]) -> None:
    """Tras el dedup FASE 1, marca `processed_at` + `processing_outcome` de los eventos tocados.

    Los que quedaron en un par candidato (nuevos o existentes) → `'pending'` (esperan la FASE 2
    LLM del slice 2 que confirma/rechaza). Los nuevos SIN par → `'unique'`. Aplica por igual a
    eventos de extracción LLM y de proveedor (requisito: marcar el estado de CADA evento)."""
    pending = sorted(in_pair)
    unique = [i for i in new_event_ids if i not in in_pair]
    if pending:
        conn.execute(
            text(
                "UPDATE mod_calendar_events SET processed_at = NOW(), "
                "processing_outcome = 'pending' WHERE id = ANY(:ids)"
            ),
            {"ids": pending},
        )
    if unique:
        conn.execute(
            text(
                "UPDATE mod_calendar_events SET processed_at = NOW(), "
                "processing_outcome = 'unique' WHERE id = ANY(:ids)"
            ),
            {"ids": unique},
        )


def _mark_dedup(conn: Connection, user_id: int, new_rows: list[DedupRow]) -> list[DedupPair]:
    """Corre el dedup determinista FASE 1, registra los pares candidatos y marca el estado de
    procesamiento de los eventos nuevos. Devuelve los pares marcados (para la traza)."""
    new_rows = _with_commitment(conn, new_rows)
    existing = _existing_rows(conn, user_id, new_rows)
    pairs = mark_duplicates(new_rows, existing)
    in_pair: set[int] = set()
    for p in pairs:
        in_pair.update((p.a_id, p.b_id))
    if pairs:
        conn.execute(
            text(
                """
                INSERT INTO mod_calendar_dedup_candidates
                  (user_id, event_a_id, event_b_id, reason, score)
                VALUES (:uid, :a, :b, :reason, :score)
                ON CONFLICT (event_a_id, event_b_id) DO NOTHING
                """
            ),
            [
                {"uid": user_id, "a": p.a_id, "b": p.b_id, "reason": p.reason, "score": p.score}
                for p in pairs
            ],
        )
    _mark_processed(conn, [r.event_id for r in new_rows], in_pair)
    if pairs:
        _log.info("calendar.dedup.marked", pairs=len(pairs))
    return pairs


class CalendarModule:
    """Extrae eventos a `mod_calendar_events` y marca duplicados candidatos (sin fusionar)."""

    slug: ClassVar[str] = "calendar"
    #: Lo lee el ruteo Y el prompt agrupado («Interés: …»): si acá solo dijera «eventos de la
    #: persona», el agrupado descartaría los anuncios aunque el prompt del módulo los pida
    #: (medido 2026-09-05: el hackathon del 14 salía con el prompt solo y no en el agrupado).
    interest: ClassVar[str] = (
        "Fechas y eventos con fecha concreta: los compromisos de la persona (citas, reuniones, "
        "clases, exámenes, entregas, vuelos, turnos médicos, vencimientos, cumpleaños, viajes) y "
        "también las convocatorias o eventos abiertos que le anuncian (hackathones, conferencias, "
        "charlas, plazos de inscripción, lanzamientos con fecha), con estado anuncio; y los avisos "
        "que CANCELAN o CAMBIAN una reserva, cita, vuelo o inscripción ya comunicada, aunque no "
        "repitan la fecha (hay que retirar o corregir lo que ya está en el calendario). "
        "NO ofertas "
        "comerciales ni fechas de publicación de artículos."
    )
    extraction_schema: ClassVar[type[ExtractionItem]] = CalendarEventItem
    extraction_prompt: ClassVar[str] = CALENDAR_SYSTEM_PROMPT
    capabilities: ClassVar[frozenset[str]] = frozenset(
        {CAP_EXTRACT, CAP_PROVIDE_DOMAIN, CAP_VERIFY}
    )
    consumes_kinds: ClassVar[frozenset[SourceKind]] = frozenset(
        {SourceKind.EMAIL, SourceKind.CHAT, SourceKind.NOTES}
    )
    depends_on: ClassVar[tuple[str, ...]] = ()
    optional_deps: ClassVar[tuple[str, ...]] = ()
    #: `()` = dedup por MECANISMO PROPIO: la unicidad del vértice-evento la da la CONSOLIDACIÓN
    #: (`mod_calendar_consolidated`, ADR-018), no un UNIQUE sobre la fila cruda — los crudos
    #: coexisten; la FASE 1 solo marca pares candidatos.
    identity_fields: ClassVar[tuple[str, ...]] = ()

    async def verify(self, items: Sequence[ExtractionItem], ctx: VerifyContext) -> VerifyOutcome:
        """Segunda verificación (fase de extracción, sin DB): fechas a ≥ 9 meses de la recepción
        del mensaje → juez atómico. Ver `verify.py`."""
        return await verify_dates(items, ctx)

    async def persist(self, ctx: ModuleContext, items: Sequence[ExtractionItem]) -> int:
        """Entrypoint del orquestador; delega la unicidad a `self.dedup`."""
        return await self.dedup(ctx, items)

    async def dedup(self, ctx: ModuleContext, items: Sequence[ExtractionItem]) -> int:
        """Mecanismo propio (`()` en `identity_fields`): inserta los eventos validados y marca pares
        candidatos de duplicado (FASE 1), todo en `ctx.conn` (atómico con el cursor de extracción).
        La unicidad del vértice la da la CONSOLIDACIÓN, no un UNIQUE sobre la fila cruda. Devuelve
        cuántos eventos insertó."""
        events = [_to_local(i) for i in items if isinstance(i, CalendarEventItem)]
        # Una propuesta de chat sin confirmar («¿qué tal si…?», «¿quién se apunta?») no es
        # evento, ni anuncio: se descarta antes de insertar (`calendar.propuestas`).
        events, _ = drop_chat_proposals(ctx.conn, ctx.user_id, events)
        # Cambios por mensaje (`cambios.py`): lo `cancelado`/`reprogramado` retira la versión
        # ANTERIOR del mismo compromiso; el item cancelado no se guarda (solo ubica qué cancela).
        changes = [e for e in events if e.cambio != NUEVO]
        superseded = supersede(ctx.conn, ctx.user_id, changes)
        for s in superseded:
            ctx.trace.entity(
                "mod_calendar_events",
                id=s.event_id,
                label=f"{s.kind} por mensaje ({s.method})",
                status="warn",
                source_inbox_ids=(s.by_inbox_id,),
            )
        events = [e for e in events if e.cambio != CANCELADO]
        if not events:
            return len(superseded)
        new_rows = _insert_events(ctx.conn, ctx.user_id, events)
        # Un cambio del MISMO lote (la reserva y su cancelación en el mismo reproceso): antes de
        # insertar no había nada que cancelar; ahora sí (lo de mensajes anteriores al cambio).
        superseded.extend(
            supersede(ctx.conn, ctx.user_id, [e for e in changes if e.cambio != NUEVO])
        )
        # Llegada tardía: un mensaje más viejo que un cambio ya aplicado a su referencia no
        # resucita la versión reemplazada (nace cancelado).
        late = {
            s.event_id: s
            for s in late_arrivals(
                ctx.conn,
                ctx.user_id,
                [(ev, r.event_id) for ev, r in zip(events, new_rows, strict=True)],
            )
        }
        superseded.extend(late.values())
        # Traza: una ENTIDAD por evento (no-op si la traza está apagada).
        ents: dict[int, TraceNode] = {}
        for ev, r in zip(events, new_rows, strict=True):
            label = r.title.strip() or "(sin título)"
            if r.starts_on is not None:
                label = f"{label} · {r.starts_on}"
            ents[r.event_id] = ctx.trace.entity(
                "mod_calendar_events",
                id=r.event_id,
                label=label,
                status="warn" if r.event_id in late else "ok",
                source_inbox_ids=ev.source_inbox_ids,
            )
            if r.event_id in late:
                ents[r.event_id].decision(
                    f"llegada tardía: ya lo reemplazó el mensaje #{late[r.event_id].by_inbox_id}",
                    status="warn",
                )
            if ev.verification is not None:
                v = ev.verification
                ents[r.event_id].decision(
                    f"{v.field} verificado: {v.original} → {v.corrected}",
                    detail={
                        "original": v.original,
                        "corrected": v.corrected,
                        "rationale": v.rationale,
                        "confidence": v.confidence,
                    },
                    status="warn",
                )
        # Traza: dedup FASE 1 → comparación "vs evento #other" bajo la entidad que toca el par.
        pairs = _mark_dedup(ctx.conn, ctx.user_id, new_rows)
        steps: dict[int, TraceNode] = {}
        for p in pairs:
            for eid in (p.a_id, p.b_id):
                if eid not in ents:
                    continue  # el otro lado es un evento pre-existente, no de este mensaje
                other = p.b_id if eid == p.a_id else p.a_id
                step = steps.get(eid)
                if step is None:
                    step = ents[eid].step("dedup")
                    steps[eid] = step
                step.decision(
                    f"vs evento #{other}",
                    ref=("mod_calendar_events", other),
                    detail={"reason": p.reason, "score": p.score},
                    status="warn",
                )
        return len(events) + len(superseded)

    async def health_check(self) -> HealthResult:
        return HealthResult(
            status="healthy", detail="calendar module ready", checked_at=datetime.now(UTC)
        )

    def read_for_inbox(
        self, conn: Connection, user_id: int, inbox_ids: Sequence[int]
    ) -> list[dict[str, Any]]:
        """Eventos públicos (fila cruda) atribuidos a `inbox_ids`. NO expone el estado interno de
        dedup (`mod_calendar_dedup_candidates`, columnas de control de la FASE 1)."""
        rows = (
            conn.execute(
                text(
                    """
                    SELECT title, starts_on, ends_on, start_time, end_time, location, evidence
                    FROM mod_calendar_events
                    WHERE user_id = :uid AND CAST(:ids AS BIGINT[]) && source_inbox_ids
                    ORDER BY id
                    """
                ),
                {"uid": user_id, "ids": list(inbox_ids)},
            )
            .mappings()
            .all()
        )
        return [dict(r) for r in rows]

    def forget_inbox(self, conn: Connection, user_id: int, inbox_ids: Sequence[int]) -> int:
        """Olvida lo aportado por `inbox_ids` a los eventos (fila cruda): les saca la referencia y
        borra solo la fila huérfana. NO toca el consolidado ni los candidatos de dedup (estado que
        trasciende al mensaje)."""
        return forget_inbox_rows(conn, "mod_calendar_events", user_id=user_id, inbox_ids=inbox_ids)

    def provide_domain(self, conn: Connection, user_id: int) -> CalendarDomainReader:
        """Capacidad `provide_domain`: handle del calendario CONSOLIDADO (lectura por rango +
        `contribute` para que otros módulos propongan eventos). Lo reciben (vía
        `ctx.deps['calendar']`) los módulos que declaran `'calendar'` en `depends_on`."""
        return CalendarDomainReader(conn, user_id)


def recheck_candidates(
    conn: Connection, user_id: int, *, series_only: bool = False, live_only: bool = False
) -> dict[str, int]:
    """Vuelve a correr la FASE 1 sobre TODOS los eventos del user (todos contra todos, no solo
    nuevos contra existentes) con la compuerta VIGENTE, y registra los pares candidatos que
    faltaban. Herramienta de mantenimiento para cuando la compuerta se recalibra (2026-09-08:
    los «Comienzo de clases» del Britano nunca fueron par): los pares ya decididos por la FASE 2
    (`confirmed`/`rejected`) no se tocan ni se vuelven a preguntar (`ON CONFLICT DO NOTHING`).

    Dos copias que YA están en el mismo consolidado (un evento y su eco del proveedor) no se
    registran: ya están juntas y solo le gastarían una llamada al juez. `series_only` acota a
    los pares entre dos SERIES (lo que cambió el 2026-10-01: dos series se comparan por patrón),
    para no reabrir todo el histórico por un ajuste que solo toca a las recurrentes.

    `live_only` es el BARRIDO que corre en cada ciclo del calendario: solo lo que sigue vigente
    (de hoy en adelante, o una serie) y que no esté en un consolidado borrado. La comparación al
    ingresar (nuevos contra existentes) es el camino rápido; el barrido es la red: garantiza que
    ningún par vigente se quede sin mirar por la vía de entrada, el orden de llegada o un evento
    que cambió de fecha después. Es determinista y barato (segundos sobre todo el calendario).
    Devuelve `{"events", "pairs", "new_candidates"}`."""
    live = (
        "AND (COALESCE(e.ends_on, e.starts_on) >= CURRENT_DATE OR cardinality(e.recurrence) > 0) "
        "AND NOT EXISTS (SELECT 1 FROM mod_calendar_event_links l "
        "  JOIN mod_calendar_consolidated k ON k.id = l.consolidated_id "
        "  WHERE l.event_id = e.id AND k.deleted) "
        if live_only
        else ""
    )
    rows = [
        _dedup_row(r)
        for r in conn.execute(
            text(
                "SELECT e.id, e.title, e.location, e.starts_on, e.ends_on, "
                f"{series_time_sql('e', 'start_time')} AS start_time, "
                f"{series_time_sql('e', 'end_time')} AS end_time, "
                f"e.recurrence, e.commitment, {_CONTEXT_SQL} AS context "
                f"FROM mod_calendar_events e WHERE e.user_id = :uid {live}"
                "ORDER BY e.starts_on, e.id"
            ),
            {"uid": user_id},
        ).mappings()
    ]
    pairs = mark_duplicates(rows, [])
    group = {
        int(e): int(k)
        for e, k in conn.execute(
            text(
                "SELECT event_id, consolidated_id FROM mod_calendar_event_links "
                "WHERE user_id = :uid"
            ),
            {"uid": user_id},
        )
    }
    recurring = {r.event_id for r in rows if r.recurrence}
    pairs = [
        p
        for p in pairs
        if not (group.get(p.a_id) is not None and group.get(p.a_id) == group.get(p.b_id))
        and (not series_only or (p.a_id in recurring and p.b_id in recurring))
    ]
    inserted: list[int] = []
    for p in pairs:
        row = conn.execute(
            text(
                """
                INSERT INTO mod_calendar_dedup_candidates
                  (user_id, event_a_id, event_b_id, reason, score)
                VALUES (:uid, :a, :b, :reason, :score)
                ON CONFLICT (event_a_id, event_b_id) DO NOTHING
                RETURNING event_a_id, event_b_id
                """
            ),
            {"uid": user_id, "a": p.a_id, "b": p.b_id, "reason": p.reason, "score": p.score},
        ).first()
        if row is not None:
            inserted.extend((int(row[0]), int(row[1])))
    if inserted:
        conn.execute(
            text(
                "UPDATE mod_calendar_events SET processed_at = NOW(), "
                "processing_outcome = 'pending' WHERE id = ANY(:ids)"
            ),
            {"ids": sorted(set(inserted))},
        )
    stats = {"events": len(rows), "pairs": len(pairs), "new_candidates": len(inserted) // 2}
    _log.info("calendar.dedup.rechecked", user_id=user_id, **stats)
    return stats
