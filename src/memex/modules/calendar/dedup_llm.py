"""Dedup FASE 2 (ADR-015 §4): desambiguación LLM de los pares candidatos de la FASE 1.

La FASE 1 (`dedup.py`, determinista) marca pares que PODRÍAN ser el mismo evento. La FASE 2 le
pregunta al LLM, par por par, si realmente lo son, con **sesgo a coexistir**: ante la duda NO se
fusionan (un falso "no son el mismo" deja dos copias —recuperable—; un falso "sí" pierde un
evento). El resultado pasa cada par de `candidate` a `confirmed`/`rejected` con su razón y
confianza; los `confirmed` alimentan la consolidación (slice 3).

Best-effort por par + idempotente: solo procesa `status='candidate'`, así re-correr no re-llama.
Cada llamada se registra en `llm_calls` (`purpose="calendar_dedup"`). Cliente LLM inyectable.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import date, time

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.core.observability import CostAccum, record_llm_call
from memex.core.trace import attach_to_entity
from memex.curaduria.lotes import armar_lotes, decidir_pares, enlaces_faltantes
from memex.curaduria.motor import Ficha, curar
from memex.db import connection
from memex.llm import ChatMessage, LLMClient, LLMResult, aclose_llm, build_llm_client
from memex.llm.client import LLMDeferError
from memex.logging import get_logger
from memex.modules.calendar.dedup import (
    PAIR_IS_CURRENT_SQL,
    _compact,
    _pattern_key,
    series_time_sql,
)
from memex.modules.calendar.prompt import CALENDAR_DEDUP_SYSTEM_PROMPT
from memex.modules.calendar.recurrence import describe, is_recurring, occurs_on
from memex.modules.calendar.settings import llm_on_past_events

_log = get_logger("memex.modules.calendar.dedup_llm")

_DEFAULT_LIMIT = 200
_MAX_TOKENS = 256
#: Tope de pares que mira la pasada sin juez por corrida (es una lectura y una comparación de
#: textos: barata; el tope solo evita cargar una tabla descomunal de una vez).
_SETTLE_LIMIT = 5000


@dataclass(frozen=True)
class DedupDecision:
    """Veredicto del LLM sobre un par: ¿son el mismo evento real?"""

    same: bool
    confidence: float
    rationale: str


@dataclass(frozen=True)
class PairEventView:
    """Vista mínima de un evento para mostrarle al LLM (sin ids internos sensibles)."""

    title: str
    starts_on: date
    ends_on: date | None
    start_time: time | None
    end_time: time | None
    location: str
    description: str
    #: Regla de recurrencia del maestro (vacío si es un evento único): el juez debe saber que A
    #: es «todas las clases de lunes a viernes» y B «la clase del 2 de septiembre».
    recurrence: tuple[str, ...] = ()


@dataclass
class DedupPhase2Stats:
    """Resumen de una corrida de la FASE 2."""

    pairs: int = 0
    confirmed: int = 0
    rejected: int = 0
    errors: int = 0
    #: Pares resueltos SIN juez por ser copias idénticas (`settle_identical`): gratis, y por eso
    #: también alcanza a los vencidos que la perilla deja fuera del juez.
    settled: int = 0
    #: Pares que heredaron la decisión ya tomada sobre otra copia del mismo par (sin juez).
    inherited: int = 0
    #: Costo LLM acumulado. Calendar cruza varios sources → todo va sin source; el total
    #: bajo `calendar.dedup2.end` ya atribuye el costo a calendar (visible, no perdido).
    cost: CostAccum = field(default_factory=CostAccum)


def _fmt_event(label: str, e: PairEventView) -> str:
    fecha = e.starts_on.isoformat()
    if e.ends_on is not None and e.ends_on != e.starts_on:
        fecha += f"..{e.ends_on.isoformat()}"
    if e.start_time is not None:
        hora = e.start_time.strftime("%H:%M")
        if e.end_time is not None:
            hora += f"-{e.end_time.strftime('%H:%M')}"
    else:
        hora = "sin hora"
    lugar = e.location or "(sin lugar)"
    desc = f", detalle={e.description!r}" if e.description else ""
    rec = f", recurrencia={describe(e.recurrence)!r}" if is_recurring(e.recurrence) else ""
    return f"{label}: titulo={e.title!r}, fecha={fecha}, hora={hora}, lugar={lugar!r}{desc}{rec}"


def _parse_decision(content: str) -> DedupDecision:
    """Parsea la respuesta del LLM. Ambigüedad/falla → NO son el mismo (sesgo a coexistir)."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return DedupDecision(same=False, confidence=0.0, rationale="parse_fallback")
    if not isinstance(data, dict):
        return DedupDecision(same=False, confidence=0.0, rationale="parse_fallback")
    same = data.get("same")
    if not isinstance(same, bool):
        return DedupDecision(same=False, confidence=0.0, rationale="parse_fallback")
    raw_conf = data.get("confidence")
    confidence = float(raw_conf) if isinstance(raw_conf, (int, float)) else 0.0
    confidence = max(0.0, min(1.0, confidence))
    rationale = str(data.get("rationale") or "")[:500]
    return DedupDecision(same=same, confidence=confidence, rationale=rationale)


async def disambiguate_pair(
    llm: LLMClient, a: PairEventView, b: PairEventView
) -> tuple[DedupDecision, LLMResult]:
    """Le pregunta al LLM si A y B son el mismo evento. Devuelve la decisión + el LLMResult (para
    registrar el costo). Sesgo a coexistir aplicado en el parseo."""
    user_content = (
        "¿Estos dos eventos son el MISMO evento de la vida real?\n\n"
        f"{_fmt_event('A', a)}\n{_fmt_event('B', b)}"
    )
    result = await llm.complete(
        [
            ChatMessage("system", CALENDAR_DEDUP_SYSTEM_PROMPT),
            ChatMessage("user", user_content),
        ],
        response_format="json_object",
        temperature=0.0,
        max_tokens=_MAX_TOKENS,
    )
    return _parse_decision(result.content), result


# --- worker ------------------------------------------------------------------------ #


@dataclass(frozen=True)
class _Candidate:
    pair_id: int
    a_id: int
    b_id: int
    a: PairEventView
    b: PairEventView


#: Qué par cuenta como vigente: una sola definición para el juez, el envío y la vara.
_PAIR_IS_CURRENT_SQL = PAIR_IS_CURRENT_SQL


def _count_past_candidates(conn: Connection, user_id: int) -> int:
    """Pares `candidate` VENCIDOS que el gate de `llm_on_past_events` deja sin juzgar (para el
    log: nada de saltos silenciosos)."""
    return int(
        conn.execute(
            text(
                f"""
                SELECT count(*)
                FROM mod_calendar_dedup_candidates c
                JOIN mod_calendar_events ea ON ea.id = c.event_a_id
                JOIN mod_calendar_events eb ON eb.id = c.event_b_id
                WHERE c.user_id = :uid AND c.status = 'candidate'
                  AND NOT ({_PAIR_IS_CURRENT_SQL})
                """
            ),
            {"uid": user_id},
        ).scalar_one()
    )


def _load_candidates(
    conn: Connection, user_id: int, limit: int, *, include_past: bool
) -> list[_Candidate]:
    past_filter = "" if include_past else f"AND {_PAIR_IS_CURRENT_SQL}"
    rows = (
        conn.execute(
            text(
                f"""
                SELECT c.id AS pair_id, c.event_a_id, c.event_b_id,
                       ea.title AS a_title, ea.starts_on AS a_starts, ea.ends_on AS a_ends,
                       {series_time_sql("ea", "start_time")} AS a_st,
                       {series_time_sql("ea", "end_time")} AS a_et,
                       ea.location AS a_loc, ea.description AS a_desc,
                       eb.title AS b_title, eb.starts_on AS b_starts, eb.ends_on AS b_ends,
                       {series_time_sql("eb", "start_time")} AS b_st,
                       {series_time_sql("eb", "end_time")} AS b_et,
                       eb.location AS b_loc, eb.description AS b_desc,
                       ea.recurrence AS a_rec, eb.recurrence AS b_rec
                FROM mod_calendar_dedup_candidates c
                JOIN mod_calendar_events ea ON ea.id = c.event_a_id
                JOIN mod_calendar_events eb ON eb.id = c.event_b_id
                WHERE c.user_id = :uid AND c.status = 'candidate'
                  {past_filter}
                ORDER BY c.id
                LIMIT :limit
                """
            ),
            {"uid": user_id, "limit": limit},
        )
        .mappings()
        .all()
    )
    out: list[_Candidate] = []
    for r in rows:
        out.append(
            _Candidate(
                pair_id=int(r["pair_id"]),
                a_id=int(r["event_a_id"]),
                b_id=int(r["event_b_id"]),
                a=PairEventView(
                    title=str(r["a_title"]),
                    starts_on=r["a_starts"],
                    ends_on=r["a_ends"],
                    start_time=r["a_st"],
                    end_time=r["a_et"],
                    location=str(r["a_loc"]),
                    description=str(r["a_desc"]),
                    recurrence=tuple(r["a_rec"] or ()),
                ),
                b=PairEventView(
                    title=str(r["b_title"]),
                    starts_on=r["b_starts"],
                    ends_on=r["b_ends"],
                    start_time=r["b_st"],
                    end_time=r["b_et"],
                    location=str(r["b_loc"]),
                    description=str(r["b_desc"]),
                    recurrence=tuple(r["b_rec"] or ()),
                ),
            )
        )
    return out


#: Un título más corto que esto («Cena», «Clase») no identifica a un evento por sí solo: dos
#: distintos pueden llamarse igual. Esos van al juez.
_IDENTICAL_MIN_TITLE = 8


def is_identical_copy(a: PairEventView, b: PairEventView) -> bool:
    """¿Son la MISMA ficha repetida? Mismo título (sin espacios, tildes ni signos), mismo día,
    misma hora, mismo fin, mismo patrón de repetición, y el lugar igual o ausente en una de las
    dos. Para eso no hace falta un juez: es determinista, gratis y no depende de que haya cuota."""
    title = _compact(a.title)
    if len(title) < _IDENTICAL_MIN_TITLE or title != _compact(b.title):
        return False
    if a.starts_on != b.starts_on or a.start_time != b.start_time:
        return False
    if (a.ends_on or a.starts_on) != (b.ends_on or b.starts_on):
        return False
    if _pattern_key(a.recurrence) != _pattern_key(b.recurrence):
        return False
    la, lb = _compact(a.location), _compact(b.location)
    return not la or not lb or la == lb


def is_occurrence_copy(
    serie: PairEventView,
    suelto: PairEventView,
    conocidas: Collection[tuple[str, time]] = (),
) -> bool:
    """¿`suelto` es la misma ficha que una FECHA de la serie? Cae un día en que la serie ocurre, y
    se llama igual y es a la misma hora que la serie, o que otro aviso suelto que ya está unido a
    ella (`conocidas`: título compacto + hora). El recordatorio de la reunión de todas las semanas
    llega cada semana con el mismo nombre: eso se decide una vez, no una vez por semana. El lugar,
    igual o ausente en uno de los dos."""
    if not is_recurring(serie.recurrence) or is_recurring(suelto.recurrence):
        return False
    if suelto.start_time is None or (suelto.ends_on or suelto.starts_on) != suelto.starts_on:
        return False
    title = _compact(suelto.title)
    if len(title) < _IDENTICAL_MIN_TITLE:
        return False
    if not occurs_on(
        serie.starts_on, serie.recurrence, suelto.starts_on, start_time=serie.start_time
    ):
        return False
    la, lb = _compact(serie.location), _compact(suelto.location)
    if la and lb and la != lb:
        return False
    propia = (_compact(serie.title), serie.start_time)
    return (title, suelto.start_time) == propia or (title, suelto.start_time) in conocidas


def _copias_de_la_serie(
    conn: Connection, user_id: int, serie_id: int
) -> tuple[set[tuple[str, time]], set[str]]:
    """Lo que ya se sabe de una serie: los avisos sueltos que están en su mismo consolidado
    (título compacto + hora: «son el mismo evento», por el juez o por la persona) y los títulos de
    los que alguien dijo que NO eran de ella (esos no se confirman por regla)."""
    unidas = {
        (_compact(str(r[0])), r[1])
        for r in conn.execute(
            text(
                """
                SELECT e.title, e.start_time
                  FROM mod_calendar_event_links ls
                  JOIN mod_calendar_event_links lm
                    ON lm.consolidated_id = ls.consolidated_id AND lm.event_id <> ls.event_id
                  JOIN mod_calendar_events e ON e.id = lm.event_id
                 WHERE ls.event_id = :s AND e.user_id = :u
                   AND cardinality(e.recurrence) = 0 AND e.start_time IS NOT NULL
                   AND e.provider_status IS DISTINCT FROM 'cancelled'
                """
            ),
            {"s": serie_id, "u": user_id},
        )
    }
    rechazadas = {
        _compact(str(r[0]))
        for r in conn.execute(
            text(
                """
                SELECT e.title
                  FROM mod_calendar_dedup_candidates d
                  JOIN mod_calendar_events e
                    ON e.id = CASE WHEN d.event_a_id = :s THEN d.event_b_id ELSE d.event_a_id END
                 WHERE d.user_id = :u AND d.status = 'rejected'
                   AND d.decided_by IN ('llm', 'manual')
                   AND (d.event_a_id = :s OR d.event_b_id = :s)
                """
            ),
            {"s": serie_id, "u": user_id},
        )
    }
    return unidas, rechazadas


def _confirm_by_rule(conn: Connection, pair_ids: Sequence[int], rationale: str) -> None:
    conn.execute(
        text(
            """
            UPDATE mod_calendar_dedup_candidates
            SET status = 'confirmed', decided_by = 'rule', confidence = 1.0,
                rationale = :rat, decided_at = NOW()
            WHERE id = ANY(:ids) AND status = 'candidate'
            """
        ),
        {"ids": list(pair_ids), "rat": rationale},
    )


def settle_identical(conn: Connection, user_id: int) -> int:
    """Confirma por REGLA los pares `candidate` que no necesitan juez, vencidos incluidos (la
    perilla de «no gastar en lo pasado» no aplica: acá no se gasta): las copias idénticas, y el
    aviso suelto que es una fecha de una serie con el mismo nombre y hora (`is_occurrence_copy`).
    Devuelve cuántos."""
    candidates = _load_candidates(conn, user_id, _SETTLE_LIMIT, include_past=True)
    identical: list[int] = []
    de_serie: list[int] = []
    sabido: dict[int, tuple[set[tuple[str, time]], set[str]]] = {}
    for c in candidates:
        if is_identical_copy(c.a, c.b):
            identical.append(c.pair_id)
            continue
        ra, rb = is_recurring(c.a.recurrence), is_recurring(c.b.recurrence)
        if ra == rb:
            continue
        serie_id, serie, suelto = (c.a_id, c.a, c.b) if ra else (c.b_id, c.b, c.a)
        if serie_id not in sabido:
            sabido[serie_id] = _copias_de_la_serie(conn, user_id, serie_id)
        unidas, rechazadas = sabido[serie_id]
        if _compact(suelto.title) in rechazadas:
            continue
        if is_occurrence_copy(serie, suelto, unidas):
            de_serie.append(c.pair_id)
    if identical:
        _confirm_by_rule(conn, identical, "copia idéntica: mismo título, día, hora y lugar")
        _log.info("calendar.dedup2.settled_identical", user_id=user_id, pairs=len(identical))
    if de_serie:
        _confirm_by_rule(
            conn, de_serie, "una fecha de la serie: mismo nombre y hora que la serie o sus avisos"
        )
        _log.info("calendar.dedup2.settled_occurrence", user_id=user_id, pairs=len(de_serie))
    return len(identical) + len(de_serie)


def _inherit_decision(conn: Connection, cand: _Candidate) -> bool:
    """Si OTRO par entre copias de los mismos dos eventos ya fue decidido (por el juez o a mano),
    este par hereda esa decisión sin volver a preguntar. Dos copias que están en el mismo
    consolidado son el mismo evento: «la clase» contra «la cita» se decide una vez, no una vez
    por cada copia cruda de cada uno (se llegó a juzgar el mismo par seis veces). Devuelve True
    si heredó."""
    row = conn.execute(
        text(
            """
            SELECT d.status, d.confidence, d.rationale
              FROM mod_calendar_event_links la
              JOIN mod_calendar_event_links lb
                ON lb.event_id = :b AND lb.consolidated_id <> la.consolidated_id
              JOIN mod_calendar_event_links sa ON sa.consolidated_id = la.consolidated_id
              JOIN mod_calendar_event_links sb ON sb.consolidated_id = lb.consolidated_id
              JOIN mod_calendar_dedup_candidates d
                ON d.status IN ('confirmed', 'rejected')
               AND d.decided_by IN ('llm', 'manual')
               AND ((d.event_a_id = sa.event_id AND d.event_b_id = sb.event_id)
                 OR (d.event_a_id = sb.event_id AND d.event_b_id = sa.event_id))
             WHERE la.event_id = :a
             ORDER BY d.decided_at DESC NULLS LAST
             LIMIT 1
            """
        ),
        {"a": cand.a_id, "b": cand.b_id},
    ).first()
    if row is None:
        return False
    conn.execute(
        text(
            """
            UPDATE mod_calendar_dedup_candidates
            SET status = :status, decided_by = 'rule', confidence = :conf,
                rationale = :rat, decided_at = NOW()
            WHERE id = :id AND status = 'candidate'
            """
        ),
        {
            "id": cand.pair_id,
            "status": str(row[0]),
            "conf": row[1],
            "rat": ("misma decisión que otra copia del mismo par: " + str(row[2] or ""))[:1000],
        },
    )
    return True


def _record_decision(conn: Connection, pair_id: int, decision: DedupDecision) -> None:
    conn.execute(
        text(
            """
            UPDATE mod_calendar_dedup_candidates
            SET status = :status, decided_by = 'llm', confidence = :conf,
                rationale = :rat, decided_at = NOW()
            WHERE id = :id
            """
        ),
        {
            "id": pair_id,
            "status": "confirmed" if decision.same else "rejected",
            "conf": decision.confidence,
            "rat": decision.rationale,
        },
    )


def _attach_desempate(
    conn: Connection, user_id: int, cand: _Candidate, call_id: int, decision: DedupDecision
) -> None:
    """Cuelga el desempate LLM (FASE 2) a la entidad de UNO de los dos eventos del par —el que tenga
    nodo de traza— como hoja `llm` con su costo y output crudo. Solo uno (no doble-contar el costo);
    no-op si ninguno fue extraído por-mensaje (batch)."""
    for event_id, other in ((cand.a_id, cand.b_id), (cand.b_id, cand.a_id)):
        node = attach_to_entity(conn, user_id=user_id, table="mod_calendar_events", ref_id=event_id)
        if node is not None:
            node.llm(
                call_id,
                label=f"desempate LLM · vs #{other}",
                status="ok",
                detail={"same": decision.same, "confidence": round(decision.confidence, 2)},
            )
            return


async def run_dedup_phase2(
    user_id: int,
    *,
    limit: int = _DEFAULT_LIMIT,
    client: LLMClient | None = None,
    include_past: bool | None = None,
) -> DedupPhase2Stats:
    """Resuelve los pares `candidate` del user con el LLM. Best-effort por par. Idempotente
    (solo toca `candidate`). `client` inyectable (tests con fake).

    Si `llm_on_past_events` está apagado (default), los pares VENCIDOS no se juzgan: quedan
    `candidate` (sin gasto) y se retoman si la perilla se prende. `include_past=True` fuerza
    juzgarlos en ESTA corrida (reparación puntual) sin tocar la perilla."""
    stats = DedupPhase2Stats()
    with connection() as conn:
        # Primero lo que no necesita juez: las copias idénticas se confirman por regla.
        stats.settled = settle_identical(conn, user_id)
        if include_past is None:
            include_past = llm_on_past_events(conn, user_id)
        candidates = _load_candidates(conn, user_id, limit, include_past=include_past)
        if not include_past:
            skipped_past = _count_past_candidates(conn, user_id)
            if skipped_past:
                _log.info("calendar.dedup2.past_skipped", user_id=user_id, pairs=skipped_past)
    if not candidates:
        _log.info("calendar.dedup2.empty", user_id=user_id)
        return stats

    owns_client = client is None
    llm: LLMClient = client or build_llm_client("calendar_dedup", user_id=user_id)
    _log.info("calendar.dedup2.start", user_id=user_id, pairs=len(candidates))
    try:
        for cand in candidates:
            with connection() as conn:
                if _inherit_decision(conn, cand):
                    stats.inherited += 1
                    continue
            stats.pairs += 1
            try:
                decision, result = await disambiguate_pair(llm, cand.a, cand.b)
            except Exception as e:  # best-effort: un par fallido no frena los demás
                stats.errors += 1
                _log.error(
                    "calendar.dedup2.pair_failed",
                    pair_id=cand.pair_id,
                    exc_type=type(e).__name__,
                    exc_msg=str(e),
                )
                continue
            with connection() as conn:
                _record_decision(conn, cand.pair_id, decision)
            call_id = record_llm_call(
                user_id=user_id,
                purpose="calendar_dedup",
                model=result.model,
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                cache_hit_tokens=result.usage.cache_hit_tokens,
                cost_usd=result.cost_usd,
                latency_ms=result.latency_ms,
                status="ok",
                # La decisión cruza varios sources (par A/B de fuentes distintas) → sin
                # source; se identifica por purpose="calendar_dedup".
                source_id=None,
                metadata={
                    "pair_id": cand.pair_id,
                    "same": decision.same,
                    "confidence": decision.confidence,
                },
            )
            # Traza: cuelga el desempate a la entidad de uno de los eventos (best-effort).
            with connection() as conn:
                _attach_desempate(conn, user_id, cand, call_id, decision)
            stats.cost.calls += 1
            stats.cost.prompt_tokens += result.usage.prompt_tokens
            stats.cost.completion_tokens += result.usage.completion_tokens
            stats.cost.cost_usd += result.cost_usd
            if decision.same:
                stats.confirmed += 1
            else:
                stats.rejected += 1
    finally:
        if owns_client:
            await aclose_llm(llm)

    _log.info(
        "calendar.dedup2.end",
        user_id=user_id,
        pairs=stats.pairs,
        confirmed=stats.confirmed,
        rejected=stats.rejected,
        errors=stats.errors,
        settled=stats.settled,
        inherited=stats.inherited,
        # Costo total de calendar (todo sin source); el evento calendar.* lo atribuye a calendar.
        llm_calls=stats.cost.calls,
        llm_cost_usd=str(stats.cost.cost_usd),
    )
    return stats


# --- curaduría por lotes (reemplaza al juez par por par) -------------------------- #

#: Lotes por corrida: el resto queda para la próxima (cada lote es una llamada al modelo).
MAX_LOTES = 12


def _contexto_eventos(conn: Connection, ids: Sequence[int]) -> dict[int, str]:
    """De dónde salió cada evento (lo que el curador puede abrir con `ver mensaje`)."""
    rows = conn.execute(
        text(
            """
            SELECT e.id, e.origin, e.provider, e.source_inbox_ids,
                   (SELECT left(COALESCE(i.payload->>'subject', i.payload->>'chat_name', ''), 90)
                      FROM inbox i WHERE i.id = e.source_inbox_ids[1]) AS asunto,
                   e.metadata->'hora_local' AS hl
            FROM mod_calendar_events e WHERE e.id = ANY(:ids)
            """
        ),
        {"ids": list(ids)},
    ).mappings()
    out: dict[int, str] = {}
    for r in rows:
        if r["provider"]:
            origen = f"copia en {r['provider']}"
        elif r["source_inbox_ids"]:
            origen = f"de los mensajes {list(r['source_inbox_ids'])} («{r['asunto'] or ''}»)"
        else:
            origen = str(r["origin"])
        local = f"; en la hora del lugar {dict(r['hl'])}" if r["hl"] else ""
        out[int(r["id"])] = f"{origen}{local}"
    return out


async def run_curaduria(
    user_id: int,
    *,
    client: LLMClient | None = None,
    include_past: bool | None = None,
    max_lotes: int = MAX_LOTES,
) -> DedupPhase2Stats:
    """Cura los pares `candidate` por LOTES (ver `memex.curaduria`): las fichas que comparten
    sospechas van juntas y el curador decide qué grupos son el mismo evento, en una llamada por
    lote. Antes: copias idénticas por regla y decisiones heredadas, sin modelo. Lo vencido no se
    cura salvo la perilla `llm_on_past_events` (o `include_past=True`). Sin cuota, para y lo
    pendiente queda `candidate` para la próxima."""
    stats = DedupPhase2Stats()
    with connection() as conn:
        stats.settled = settle_identical(conn, user_id)
        if include_past is None:
            include_past = llm_on_past_events(conn, user_id)
        cands = _load_candidates(conn, user_id, _SETTLE_LIMIT, include_past=include_past)
        pendientes: list[_Candidate] = []
        for cand in cands:
            if _inherit_decision(conn, cand):
                stats.inherited += 1
            else:
                pendientes.append(cand)
    if not pendientes:
        _log.info("calendar.curaduria.vacia", user_id=user_id, settled=stats.settled)
        return stats

    vistas: dict[int, PairEventView] = {}
    par_id: dict[tuple[int, int], int] = {}
    for cand in pendientes:
        vistas[cand.a_id], vistas[cand.b_id] = cand.a, cand.b
        par_id[(cand.a_id, cand.b_id)] = cand.pair_id
    lotes = armar_lotes(list(par_id))[:max_lotes]
    owns_client = client is None
    llm: LLMClient = client or build_llm_client("calendar_dedup", user_id=user_id)
    _log.info("calendar.curaduria.start", user_id=user_id, pares=len(par_id), lotes=len(lotes))
    try:
        for lote in lotes:
            with connection() as conn:
                contexto = _contexto_eventos(conn, lote.fichas)
            fichas = [
                Ficha(i, f"{_fmt_event('evento', vistas[i])[8:]}; {contexto.get(i, '')}")
                for i in lote.fichas
            ]
            try:
                grupos, result = await curar(
                    llm,
                    dominio="calendario",
                    criterios=CALENDAR_DEDUP_SYSTEM_PROMPT,
                    fichas=fichas,
                )
            except LLMDeferError:
                _log.warning("calendar.curaduria.sin_cuota", user_id=user_id)
                break
            except Exception as e:  # un lote fallido no frena los demás
                stats.errors += 1
                _log.error(
                    "calendar.curaduria.lote_fallido",
                    exc_type=type(e).__name__,
                    exc_msg=str(e)[:300],
                )
                continue
            decisiones = decidir_pares(lote.pares, [g.ids for g in grupos])
            motivo = {x: g for g in grupos for x in g.ids}
            with connection() as conn:
                for (a, b), same in decisiones.items():
                    g = motivo.get(a) if same else None
                    _record_decision(
                        conn,
                        par_id[(a, b)],
                        DedupDecision(
                            same=same,
                            confidence=g.confianza if g else 0.9,
                            rationale=("curaduría: " + (g.motivo if g else "quedaron aparte"))[
                                :500
                            ],
                        ),
                    )
                    stats.confirmed += int(same)
                    stats.rejected += int(not same)
                for a, b in enlaces_faltantes(lote.pares, [g.ids for g in grupos]):
                    conn.execute(
                        text(
                            """
                            INSERT INTO mod_calendar_dedup_candidates
                              (user_id, event_a_id, event_b_id, reason, score, status, decided_by,
                               confidence, rationale, decided_at)
                            VALUES (:u, :a, :b, 'curaduria', 0, 'confirmed', 'llm', :c, :r, NOW())
                            ON CONFLICT (event_a_id, event_b_id) DO UPDATE
                              SET status = 'confirmed', decided_by = 'llm',
                                  rationale = EXCLUDED.rationale, decided_at = NOW()
                            """
                        ),
                        {
                            "u": user_id,
                            "a": min(a, b),
                            "b": max(a, b),
                            "c": motivo[a].confianza,
                            "r": ("curaduría: " + motivo[a].motivo)[:500],
                        },
                    )
            stats.pairs += len(lote.pares)
            record_llm_call(
                user_id=user_id,
                purpose="calendar_dedup",
                model=result.model,
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                cache_hit_tokens=result.usage.cache_hit_tokens,
                cost_usd=result.cost_usd,
                latency_ms=result.latency_ms,
                status="ok",
                source_id=None,
                metadata={
                    "curaduria": True,
                    "fichas": len(lote.fichas),
                    "pares": len(lote.pares),
                    "grupos": [list(g.ids) for g in grupos],
                },
            )
            stats.cost.calls += 1
            stats.cost.prompt_tokens += result.usage.prompt_tokens
            stats.cost.completion_tokens += result.usage.completion_tokens
            stats.cost.cost_usd += result.cost_usd
    finally:
        if owns_client:
            await aclose_llm(llm)
    _log.info(
        "calendar.curaduria.end",
        user_id=user_id,
        lotes=stats.cost.calls,
        pares=stats.pairs,
        confirmed=stats.confirmed,
        rejected=stats.rejected,
        errors=stats.errors,
        settled=stats.settled,
        inherited=stats.inherited,
    )
    return stats
