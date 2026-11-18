"""Cambios por mensaje (2026-10-14): un mensaje puede CANCELAR o REEMPLAZAR un compromiso que otro
mensaje anterior ya dejó en el calendario.

Hasta acá la única cancelación que memex conocía venía del proveedor (`provider_status='cancelled'`
que trae el sync de Google). Un correo «tu reserva fue cancelada» o «ignorá la confirmación
anterior, estos son los datos nuevos» no tocaba nada: los vuelos de una reserva cancelada y
reembolsada siguieron vivos (y en Google) y una estadía que cambió de fechas se quedó con las
viejas (auditoría 2026-10-14).

El extractor marca cada item con `cambio` (`nuevo` | `reprogramado` | `cancelado`) y, si el texto
lo trae, la `referencia` que identifica el compromiso (localizador, nº de reserva/cita/orden). Acá,
en `persist`, lo que no es `nuevo` busca su versión ANTERIOR entre los eventos vivos del user y la
marca `cancelled` (misma marca que el proveedor, así la consolidación la saca del grupo, el
consolidado huérfano se tombstonea y el push la retira de Google — todo el camino ya existía).
La copia que memex escribió en Google sigue al compromiso (`cancel_own_provider_copies`): si no,
mantenía vivo el consolidado.

Cómo se encuentra la versión anterior, en este orden (determinista, sin LLM):
1. **referencia**: el código aparece en el texto del mensaje que produjo el evento;
2. **hilo**: el evento salió de un mensaje al que este responde (`in_reply_to` / `references`);
3. solo para `cancelado`: **fecha + título parecido** (misma `starts_on`, trigramas ≥ 0,45; ≥ 0,3
   si el aviso viene del mismo remitente —dominio— que el mensaje del evento). Alcanza también a
   los eventos que GOOGLE creó solo (los «fromGmail» de una reserva), no a las copias que memex
   escribió (esas siguen al compromiso en `cancel_own_provider_copies`);
4. solo para `cancelado` SIN fecha: **remitente + título parecido** (≥ 0,3): una serie que
   sigue en curso (o sin fin) o un evento futuro cuyo mensaje vino del mismo dominio que el
   aviso, y con la misma hora si las dos partes la traen. Un organizador cancela lo suyo sin
   repetir la fecha («tu orden de prematrícula para el nivel C1-3 … fue retirada»).
En las vías por título, los NÚMEROS del título tienen que coincidir (`_numbers_agree`): «Nivel
C1-2» y «Nivel C1-3» se parecen 0,33 por trigramas y son cursos distintos (la serie de septiembre,
ya terminada, cayó con el aviso de la de noviembre en la primera corrida real).
Y lo que la consolidación ya juzgó como EL MISMO evento cae junto (`cancel_group_siblings`): si
un miembro del grupo quedó `cancelado`, los demás que venían de antes del aviso también.
Siempre con el mensaje del evento ANTERIOR al que lo cancela: un backfill o un reproceso de un
correo viejo no puede cancelar lo que llegó después. Lo que ya está cancelado no se toca.

Auditoría 2026-11-07: 5 avisos de Trenia («tu tren está suprimido», 31/10 y 1/11) no tocaron los
trenes que Google había creado desde Gmail (sin mensaje de origen: la vía 3 los saltaba) ni el
extraído («Tren AVE Sevilla-Córdoba», 0,32 de parecido), y el instituto de inglés canceló el
curso C1-3 de las 15:10 sin fecha (vía ninguna): la clase siguió viva con 9 recordatorios y 9
resúmenes diarios.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.core.localtime import LOCAL_TZ
from memex.logging import get_logger
from memex.modules.calendar.recurrence import is_recurring, last_occurrence
from memex.modules.calendar.schema import CANCELADO, NUEVO, REPROGRAMADO, CalendarEventItem

_log = get_logger("memex.modules.calendar.cambios")

#: Parecido mínimo de títulos (pg_trgm `similarity` sobre `memex_norm`) para la vía fecha+título.
TITLE_SIMILARITY_MIN = 0.45
#: Parecido mínimo cuando el aviso viene del MISMO remitente (dominio) que el mensaje del evento:
#: el organizador nombra lo suyo de otra forma («Curso Nivel C1-3 - Sede Centro» por «Programa
#: Intensivo - Nivel C1-3 (Centro de Idiomas Americano)», 0,35; «Tren Trenia a Córdoba Central»
#: por «Tren AVE Sevilla-Córdoba», 0,32; casos reales 2026-11-07). El remitente es la otra mitad
#: de la prueba.
SENDER_SIMILARITY_MIN = 0.3
#: Parecido mínimo para que un `reprogramado` toque una pieza anterior de la misma referencia
#: («Estadía en…» corrige «Alojamiento en…», no el evento al que se va).
PIECE_SIMILARITY_MIN = 0.3
#: Una CANCELACIÓN no toca lo que llegó en la misma ráfaga de mensajes: un cambio de asiento manda
#: a la vez el billete nuevo y una «factura» por el viejo (de -21,49 €, cupón a crédito), y esa
#: factura tachaba el bus vigente (Veloz, 2026-10-16). La misma ráfaga es una sola operación (2 min:
#: Viajalia confirmó y canceló de verdad con 10 min de diferencia).
CANCEL_BURST = timedelta(minutes=2)


@dataclass(frozen=True)
class Superseded:
    event_id: int
    by_inbox_id: int
    kind: str  #: `cancelado` | `reprogramado`
    method: str  #: `referencia` | `hilo` | `fecha_titulo` | `remitente_titulo` | `grupo`


@dataclass(frozen=True)
class _Anchor:
    inbox_id: int
    occurred_at: datetime
    thread_ids: tuple[str, ...]
    sender_domain: str | None = None  #: dominio del remitente («trenia.es»); None en chats


_NUMS = re.compile(r"\d+")


def _numbers_agree(a: str, b: str) -> bool:
    """Los números de los dos títulos no se contradicen: uno no trae ninguno, o los de uno están
    todos en el otro («Vuelo ZZ4821» y «Vuelo ZZ 4821 del 23/10» sí; «Nivel C1-2» y «Nivel C1-3»
    no; «Sala 3» y «Sala 4» no). Los trigramas no distinguen un dígito."""
    na, nb = set(_NUMS.findall(a)), set(_NUMS.findall(b))
    return not na or not nb or na <= nb or nb <= na


def _domain(email: object) -> str | None:
    s = str(email or "").strip().lower()
    if "@" not in s:
        return None
    dom = s.rsplit("@", 1)[1].strip(" >")
    return dom if "." in dom else None


_LIVE_SQL = (
    "e.user_id = :uid AND e.origin IN ('extraction', 'module') "
    "AND e.provider_status IS DISTINCT FROM 'cancelled' "
    "AND i.occurred_at < :before AND NOT (i.id = ANY(:exclude))"
)
#: Dominio del remitente del mensaje `i` del evento («trenia.es» de trenia@clientes.trenia.es).
_SENDER_DOMAIN_SQL = "lower(split_part(COALESCE(i.payload->'from'->>'email', ''), '@', 2))"
#: Ese mensaje viene del mismo remitente que el aviso (`:dom`); un subdominio cuenta
#: («clientes.trenia.es» y «trenia.es»). Con `:dom` vacío (un chat) nunca es verdadero.
_SAME_SENDER_SQL = (
    f"(CAST(:dom AS text) <> '' AND {_SENDER_DOMAIN_SQL} <> '' AND ("
    f"{_SENDER_DOMAIN_SQL} = CAST(:dom AS text) "
    f"OR {_SENDER_DOMAIN_SQL} LIKE '%.' || CAST(:dom AS text) "
    f"OR CAST(:dom AS text) LIKE '%.' || {_SENDER_DOMAIN_SQL}))"
)


def _anchor(conn: Connection, inbox_ids: Sequence[int]) -> _Anchor | None:
    """El mensaje que trae el cambio: el más temprano del item, con su hilo."""
    row = conn.execute(
        text(
            "SELECT id, occurred_at, payload->>'in_reply_to' AS irt, "
            "payload->'references' AS refs, payload->'from'->>'email' AS sender "
            "FROM inbox WHERE id = ANY(:ids) ORDER BY occurred_at, id LIMIT 1"
        ),
        {"ids": list(inbox_ids)},
    ).first()
    if row is None:
        return None
    thread: list[str] = []
    if row[2]:
        thread.append(str(row[2]).strip().strip("<>"))
    refs = row[3]
    if isinstance(refs, list):
        thread.extend(str(r).strip().strip("<>") for r in refs if r)
    elif isinstance(refs, str) and refs.strip():
        thread.extend(x.strip("<>") for x in refs.split() if x.strip())
    return _Anchor(int(row[0]), row[1], tuple(t for t in thread if t), _domain(row[4]))


def _like(ref: str) -> str:
    esc = ref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{esc}%"


def _by_reference(
    conn: Connection,
    user_id: int,
    ref: str,
    anchor: _Anchor,
    exclude: Sequence[int],
    *,
    like_title: str | None = None,
) -> list[int]:
    """Eventos vivos cuyo mensaje de origen trae `ref`. Con `like_title` (un `reprogramado`), solo
    la PIEZA parecida: el mensaje que corrige la estadía también nombra el evento al que se va, y
    ese no cambió. Un `cancelado` no filtra: la reserva cancelada se lleva todas sus piezas."""
    extra = "AND similarity(memex_norm(e.title), memex_norm(:t)) >= :sim" if like_title else ""
    params: dict[str, object] = {
        "uid": user_id,
        "before": anchor.occurred_at,
        "exclude": list(exclude),
        "pat": _like(ref),
    }
    if like_title:
        params.update({"t": like_title, "sim": PIECE_SIMILARITY_MIN})
    rows = conn.execute(
        text(
            f"""
            SELECT DISTINCT e.id FROM mod_calendar_events e
            JOIN inbox i ON i.id = ANY(e.source_inbox_ids)
            WHERE {_LIVE_SQL}
              AND (COALESCE(i.payload->>'subject', '') || ' '
                   || COALESCE(i.payload->>'body_text', i.payload->>'text', '')) ILIKE :pat
              {extra}
            ORDER BY e.id
            """
        ),
        params,
    ).all()
    return [int(r[0]) for r in rows]


def _by_thread(
    conn: Connection, user_id: int, anchor: _Anchor, exclude: Sequence[int]
) -> list[int]:
    if not anchor.thread_ids:
        return []
    rows = conn.execute(
        text(
            f"""
            SELECT DISTINCT e.id FROM mod_calendar_events e
            JOIN inbox i ON i.id = ANY(e.source_inbox_ids)
            WHERE {_LIVE_SQL}
              AND btrim(COALESCE(i.payload->>'message_id', ''), '<>') = ANY(:mids)
            ORDER BY e.id
            """
        ),
        {
            "uid": user_id,
            "before": anchor.occurred_at,
            "exclude": list(exclude),
            "mids": list(anchor.thread_ids),
        },
    ).all()
    return [int(r[0]) for r in rows]


def _by_title_date(
    conn: Connection, user_id: int, item: CalendarEventItem, anchor: _Anchor, exclude: Sequence[int]
) -> list[int]:
    """Eventos vivos del MISMO día con título parecido: los extraídos de un mensaje anterior al
    aviso (parecido ≥ 0,45, o ≥ 0,3 si ese mensaje vino del mismo remitente) y los que el
    proveedor trajo por su cuenta —Google crea el tren o el vuelo desde el correo de la reserva y
    no entiende el aviso de Trenia— conocidos antes del aviso (`provider_updated`) y que no son la
    copia que memex escribió (esa sigue al compromiso en `cancel_own_provider_copies`)."""
    rows = conn.execute(
        text(
            f"""
            SELECT DISTINCT e.id, e.title FROM mod_calendar_events e
            JOIN inbox i ON i.id = ANY(e.source_inbox_ids)
            WHERE {_LIVE_SQL}
              AND e.starts_on = :d
              AND similarity(memex_norm(e.title), memex_norm(:t))
                  >= CASE WHEN {_SAME_SENDER_SQL} THEN :sim_sender ELSE :sim END
            UNION
            SELECT e.id, e.title FROM mod_calendar_events e
            WHERE e.user_id = :uid AND e.origin = 'provider'
              AND e.provider_status IS DISTINCT FROM 'cancelled'
              AND NOT (e.metadata ? 'memex_consolidated_id')
              AND NOT EXISTS (
                  SELECT 1 FROM mod_calendar_writeback w
                  WHERE w.user_id = e.user_id
                    AND w.provider_account_id IS NOT DISTINCT FROM e.provider_account_id
                    AND w.provider_event_id = e.provider_event_id)
              AND COALESCE(e.provider_updated, e.created_at) < :before
              AND e.starts_on = :d
              AND similarity(memex_norm(e.title), memex_norm(:t)) >= :sim
            ORDER BY 1
            """
        ),
        {
            "uid": user_id,
            "before": anchor.occurred_at,
            "exclude": list(exclude),
            "d": item.starts_on,
            "t": item.title,
            "sim": TITLE_SIMILARITY_MIN,
            "sim_sender": SENDER_SIMILARITY_MIN,
            "dom": anchor.sender_domain or "",
        },
    ).all()
    return [int(r[0]) for r in rows if _numbers_agree(str(r[1]), item.title)]


def _by_sender_title(
    conn: Connection, user_id: int, item: CalendarEventItem, anchor: _Anchor, exclude: Sequence[int]
) -> list[int]:
    """Un `cancelado` SIN fecha: lo que el MISMO remitente (dominio) dejó en el calendario y sigue
    por delante —una serie en curso (o sin fin) o un evento futuro—, con título parecido (≥ 0,3),
    números que no se contradicen y, si las dos partes traen hora, la misma hora. Una serie ya
    terminada no se toca aunque se parezca (el ciclo anterior del mismo curso). Sin remitente (un
    chat) no hay vía."""
    if not anchor.sender_domain:
        return []
    day = anchor.occurred_at.astimezone(LOCAL_TZ).date()
    rows = conn.execute(
        text(
            f"""
            SELECT DISTINCT e.id, e.title, e.starts_on, e.start_time, e.recurrence
            FROM mod_calendar_events e
            JOIN inbox i ON i.id = ANY(e.source_inbox_ids)
            WHERE {_LIVE_SQL}
              AND {_SAME_SENDER_SQL}
              AND (COALESCE(cardinality(e.recurrence), 0) > 0 OR e.starts_on >= :day)
              AND similarity(memex_norm(e.title), memex_norm(:t)) >= :sim_sender
              AND (CAST(:st AS time) IS NULL OR e.start_time IS NULL
                   OR e.start_time = CAST(:st AS time))
            ORDER BY e.id
            """
        ),
        {
            "uid": user_id,
            "before": anchor.occurred_at,
            "exclude": list(exclude),
            "dom": anchor.sender_domain,
            "day": day,
            "t": item.title,
            "sim_sender": SENDER_SIMILARITY_MIN,
            "st": item.start_time,
        },
    ).all()
    out: list[int] = []
    for eid, title, starts_on, start_time, recurrence in rows:
        if not _numbers_agree(str(title), item.title):
            continue
        rec = list(recurrence or [])
        if is_recurring(rec):
            fin = last_occurrence(starts_on, rec, start_time=start_time)
            if fin is not None and fin < day:
                continue  # el ciclo anterior del mismo curso ya terminó
        out.append(int(eid))
    return out


def _mark(
    conn: Connection,
    ids: Sequence[int],
    anchor: _Anchor,
    kind: str,
    method: str,
    refs: Sequence[str] = (),
) -> None:
    conn.execute(
        text(
            """
            UPDATE mod_calendar_events
            SET provider_status = 'cancelled',
                metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object(
                    'cancelled_by_inbox_id', CAST(:iid AS bigint),
                    'cancelled_kind', CAST(:kind AS text),
                    'cancelled_method', CAST(:method AS text),
                    'cancelled_refs', CAST(:refs AS jsonb),
                    'cancelled_at', to_jsonb(NOW()))
            WHERE id = ANY(:ids)
            """
        ),
        {
            "ids": list(ids),
            "iid": anchor.inbox_id,
            "kind": kind,
            "method": method,
            "refs": json.dumps(list(refs)),
        },
    )
    cancel_own_provider_copies(conn, ids)


def cancel_own_provider_copies(
    conn: Connection, event_ids: Sequence[int] | None = None
) -> list[int]:
    """La copia que memex ESCRIBIÓ en el proveedor (write-back) sigue al compromiso que la originó.

    Cuando memex sube un evento a Google, el pull lo reimporta como fila `origin='provider'` en el
    MISMO consolidado. Si después un mensaje cancela el compromiso, se cancelaba solo la fila
    extraída: la copia de Google mantenía vivo el consolidado (la cita reprogramada seguía en la
    agenda y en Google; 2026-10-19). Acá, si en un consolidado ya no queda ninguna fila viva que no
    sea del proveedor, se cancela también la copia que memex escribió (la de
    `mod_calendar_writeback`, nunca un evento que el dueño creó en Google). El consolidado queda
    huérfano, se tombstonea y el push la retira de Google. Con `event_ids` mira solo los
    consolidados de esas filas; sin ellos, todos (barrido). Devuelve las copias canceladas."""
    scope = (
        "AND c.id IN (SELECT consolidated_id FROM mod_calendar_event_links "
        "WHERE event_id = ANY(:ids))"
    )
    rows = (
        conn.execute(
            text(
                f"""
            SELECT p.id, src.metadata AS src_meta
            FROM mod_calendar_consolidated c
            JOIN mod_calendar_writeback w ON w.consolidated_id = c.id
            JOIN mod_calendar_events p
              ON p.provider_account_id = w.provider_account_id
             AND p.provider_event_id = w.provider_event_id
             AND p.user_id = c.user_id
            JOIN LATERAL (
                SELECT e.metadata FROM mod_calendar_event_links l
                JOIN mod_calendar_events e ON e.id = l.event_id
                WHERE l.consolidated_id = c.id AND e.provider_status = 'cancelled'
                  AND e.metadata ? 'cancelled_kind'
                ORDER BY e.id DESC LIMIT 1
            ) src ON TRUE
            WHERE p.origin = 'provider'
              AND p.provider_status IS DISTINCT FROM 'cancelled'
              AND NOT EXISTS (
                  SELECT 1 FROM mod_calendar_event_links l
                  JOIN mod_calendar_events e ON e.id = l.event_id
                  WHERE l.consolidated_id = c.id AND e.origin <> 'provider'
                    AND e.provider_status IS DISTINCT FROM 'cancelled')
              {scope if event_ids is not None else ""}
            """
            ),
            {"ids": list(event_ids or [])},
        )
        .mappings()
        .all()
    )
    copies = []
    for r in rows:
        meta = r["src_meta"] or {}
        conn.execute(
            text(
                """
                UPDATE mod_calendar_events
                SET provider_status = 'cancelled',
                    metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object(
                        'cancelled_by_inbox_id', CAST(:iid AS bigint),
                        'cancelled_kind', CAST(:kind AS text),
                        'cancelled_method', 'copia_en_proveedor',
                        'cancelled_at', to_jsonb(NOW()))
                WHERE id = :id
                """
            ),
            {
                "id": int(r["id"]),
                "iid": meta.get("cancelled_by_inbox_id"),
                "kind": meta.get("cancelled_kind"),
            },
        )
        copies.append(int(r["id"]))
    if copies:
        _log.info("calendar.cambio.copia_en_proveedor", cancelled=copies)
    return copies


def late_arrivals(
    conn: Connection, user_id: int, inserted: Sequence[tuple[CalendarEventItem, int]]
) -> list[Superseded]:
    """LLEGADA TARDÍA: un evento recién insertado cuyo mensaje es ANTERIOR a un cambio ya aplicado
    sobre la misma referencia nace cancelado. Pasa cuando los mensajes no se procesan en orden
    (la carpeta de enviados se ingirió después: el correo del dueño de las 08:41 con el itinerario
    viejo llegó cuando la emisión definitiva de las 10:13 ya había reemplazado ese itinerario, y lo
    volvía a poner en el calendario). Un `cancelado` posterior tacha cualquier pieza de la
    referencia; un `reprogramado` posterior solo las piezas parecidas a las que reemplazó."""
    out: list[Superseded] = []
    for item, event_id in inserted:
        if not item.referencias:
            continue
        anchor = _anchor(conn, item.source_inbox_ids)
        if anchor is None:
            continue
        for ref in item.referencias:
            row = conn.execute(
                text(
                    """
                    SELECT CAST(e.metadata->>'cancelled_by_inbox_id' AS bigint) AS by,
                           e.metadata->>'cancelled_kind' AS kind
                    FROM mod_calendar_events e
                    JOIN inbox i ON i.id = CAST(e.metadata->>'cancelled_by_inbox_id' AS bigint)
                    WHERE e.user_id = :uid AND e.provider_status = 'cancelled'
                      AND e.metadata->>'cancelled_by_inbox_id' IS NOT NULL
                      AND e.id <> :eid
                      AND i.occurred_at > :at + CASE
                          WHEN e.metadata->>'cancelled_kind' = :cancelado THEN :burst
                          ELSE interval '0 seconds' END
                      AND (COALESCE(i.payload->>'subject', '') || ' '
                           || COALESCE(i.payload->>'body_text', i.payload->>'text', '')) ILIKE :pat
                      AND (e.metadata->>'cancelled_kind' = :cancelado
                           OR similarity(memex_norm(e.title), memex_norm(:t)) >= :sim)
                    ORDER BY i.occurred_at DESC, e.id DESC
                    LIMIT 1
                    """
                ),
                {
                    "uid": user_id,
                    "eid": event_id,
                    "at": anchor.occurred_at,
                    "pat": _like(ref),
                    "cancelado": CANCELADO,
                    "t": item.title,
                    "sim": PIECE_SIMILARITY_MIN,
                    "burst": CANCEL_BURST,
                },
            ).first()
            if row is None:
                continue
            by, kind = int(row[0]), str(row[1])
            _mark(
                conn,
                [event_id],
                _Anchor(by, anchor.occurred_at, ()),
                kind,
                "llegada_tardia",
                (ref,),
            )
            _log.info(
                "calendar.cambio.llegada_tardia",
                user_id=user_id,
                inbox_id=anchor.inbox_id,
                event_id=event_id,
                superseded_by=by,
                kind=kind,
                referencia=ref,
            )
            out.append(Superseded(event_id, by, kind, "llegada_tardia"))
            break
    return out


def supersede(
    conn: Connection, user_id: int, items: Sequence[CalendarEventItem]
) -> list[Superseded]:
    """Aplica los items con `cambio` ≠ `nuevo`: marca `cancelled` la versión anterior de cada uno
    (ver el módulo). Devuelve qué eventos quedaron cancelados y por qué vía. Idempotente: lo ya
    cancelado no se vuelve a elegir."""
    out: list[Superseded] = []
    for item in items:
        if item.cambio == NUEVO:
            continue
        anchor = _anchor(conn, item.source_inbox_ids)
        if anchor is None:
            continue
        if item.cambio == CANCELADO:
            anchor = replace(anchor, occurred_at=anchor.occurred_at - CANCEL_BURST)
        exclude = list(item.source_inbox_ids)
        targets: list[int] = []
        method = ""
        like_title = item.title if item.cambio == REPROGRAMADO else None
        for ref in item.referencias:
            for eid in _by_reference(conn, user_id, ref, anchor, exclude, like_title=like_title):
                if eid not in targets:
                    targets.append(eid)
            method = "referencia"
        if not targets:
            targets, method = _by_thread(conn, user_id, anchor, exclude), "hilo"
        if not targets and item.cambio == CANCELADO and item.dated:
            targets, method = _by_title_date(conn, user_id, item, anchor, exclude), "fecha_titulo"
        if not targets and item.cambio == CANCELADO and not item.dated:
            targets, method = (
                _by_sender_title(conn, user_id, item, anchor, exclude),
                "remitente_titulo",
            )
        if not targets:
            _log.info(
                "calendar.cambio.sin_version_anterior",
                user_id=user_id,
                inbox_id=anchor.inbox_id,
                cambio=item.cambio,
                referencias=list(item.referencias),
                title=item.title[:80],
            )
            continue
        _mark(conn, targets, anchor, item.cambio, method, item.referencias)
        _log.info(
            "calendar.cambio.aplicado",
            user_id=user_id,
            inbox_id=anchor.inbox_id,
            cambio=item.cambio,
            method=method,
            referencias=list(item.referencias),
            cancelled=targets,
        )
        out.extend(Superseded(eid, anchor.inbox_id, item.cambio, method) for eid in targets)
        if item.cambio == CANCELADO:
            out.extend(
                Superseded(eid, anchor.inbox_id, CANCELADO, "grupo")
                for eid in cancel_group_siblings(conn, user_id, targets)
            )
    return out


def cancel_group_siblings(
    conn: Connection, user_id: int, event_ids: Sequence[int] | None = None
) -> list[int]:
    """Lo que la consolidación ya juzgó como EL MISMO evento cae junto: si un miembro de un grupo
    quedó `cancelado` por un mensaje, los demás miembros vivos que venían de mensajes ANTERIORES a
    ese aviso (o que el proveedor trajo antes y no son copia de memex) se cancelan también. El
    aviso nombra el compromiso de una forma («Tren Trenia a Madrid-Puerta del Norte-Elena
    Fuentes») y la reserva extraída de otra («Tren AVE Córdoba-Madrid», 0,21 de parecido): la vía
    fecha+título alcanzó al tren que Google creó pero no a su gemelo extraído, y el grupo siguió
    vivo en la agenda (2026-11-07). Solo `cancelado`: tras un `reprogramado` la versión nueva
    puede caer en el mismo grupo (cambió solo la hora) y no hay que tocarla. Con `event_ids` mira
    los grupos de esas filas; sin ellos, todos (barrido de la consolidación). Devuelve los ids
    cancelados."""
    scope = "AND l.event_id = ANY(:ids)" if event_ids is not None else ""
    rows = conn.execute(
        text(
            f"""
            SELECT DISTINCT ON (e.id) e.id, ci.id AS by_inbox, ci.occurred_at
            FROM mod_calendar_event_links l
            JOIN mod_calendar_events s ON s.id = l.event_id
            JOIN inbox ci ON ci.id = CAST(s.metadata->>'cancelled_by_inbox_id' AS bigint)
            JOIN mod_calendar_event_links l2 ON l2.consolidated_id = l.consolidated_id
            JOIN mod_calendar_events e ON e.id = l2.event_id AND e.id <> s.id
            WHERE s.user_id = :uid AND s.provider_status = 'cancelled'
              AND s.metadata->>'cancelled_kind' = :cancelado
              AND e.provider_status IS DISTINCT FROM 'cancelled'
              AND (
                (e.origin IN ('extraction', 'module')
                 AND (SELECT MAX(i.occurred_at) FROM inbox i WHERE i.id = ANY(e.source_inbox_ids))
                     < ci.occurred_at - :burst)
                OR (e.origin = 'provider'
                    AND NOT (e.metadata ? 'memex_consolidated_id')
                    AND NOT EXISTS (
                        SELECT 1 FROM mod_calendar_writeback w
                        WHERE w.user_id = e.user_id
                          AND w.provider_account_id IS NOT DISTINCT FROM e.provider_account_id
                          AND w.provider_event_id = e.provider_event_id)
                    AND COALESCE(e.provider_updated, e.created_at) < ci.occurred_at - :burst)
              )
              {scope}
            ORDER BY e.id, ci.occurred_at DESC
            """
        ),
        {
            "uid": user_id,
            "cancelado": CANCELADO,
            "burst": CANCEL_BURST,
            "ids": list(event_ids or []),
        },
    ).all()
    out: list[int] = []
    for eid, by_inbox, at in rows:
        _mark(conn, [int(eid)], _Anchor(int(by_inbox), at, ()), CANCELADO, "grupo")
        out.append(int(eid))
    if out:
        _log.info("calendar.cambio.grupo", user_id=user_id, cancelled=out)
    return out


#: Un código de reserva en un texto: 6+ letras/dígitos con al menos un dígito («100200300400»,
#: «HZKTWQ» no —sin dígitos no se distingue de una palabra—, «7HZKTW» sí).
_CODIGO = re.compile(r"\b(?=[A-Z0-9]*\d)[A-Z0-9]{6,}\b")
#: Hasta dónde se buscan mensajes de una reserva cancelada.
#: Un código más corto que esto no identifica una reserva (se confunde con cualquier número).
_REF_MIN_LEN = 6
_VENTANA_REFERENCIA = timedelta(days=120)


def mensajes_de_reservas_canceladas(conn: Connection, user_id: int) -> set[int]:
    """Los mensajes que hablan de una reserva que un mensaje CANCELÓ (`cancelado`, no
    reprogramado) y que no sigue viva en otro evento: sus cobros pendientes y sus tareas ya no
    aplican. Viajalia (2026-10-08): la reserva 100200300400 se canceló por falta de pago, pero
    los «hubo un problema con el pago» (sin evento propio) seguían en «pagos por resolver» y la
    tarea «completar el pago» quedaba vencida. El vínculo es el código de la reserva: el que dio
    el extractor (`cancelled_refs`) o, en lo cancelado antes de guardarlo, un código que esté a la
    vez en el mensaje que canceló y en el que creó el evento (un teléfono de contacto también está
    en los dos: por eso además ningún evento VIVO puede mencionarlo)."""
    rows = conn.execute(
        text(
            """
            SELECT e.metadata->'cancelled_refs' AS refs,
                   COALESCE(i.payload->>'subject', '') || ' '
                   || COALESCE(i.payload->>'body_text', i.payload->>'text', '') AS por,
                   (SELECT string_agg(COALESCE(o.payload->>'subject', '') || ' '
                           || COALESCE(o.payload->>'body_text', o.payload->>'text', ''), ' ')
                    FROM inbox o WHERE o.id = ANY(e.source_inbox_ids)) AS origen
            FROM mod_calendar_events e
            JOIN inbox i ON i.id = CAST(e.metadata->>'cancelled_by_inbox_id' AS bigint)
            WHERE e.user_id = :uid AND e.provider_status = 'cancelled'
              AND e.metadata->>'cancelled_kind' = :cancelado
              AND i.occurred_at > NOW() - :ventana
            """
        ),
        {"uid": user_id, "cancelado": CANCELADO, "ventana": _VENTANA_REFERENCIA},
    ).mappings()
    codigos: set[str] = set()
    for r in rows:
        refs = [str(x) for x in (r["refs"] or []) if len(str(x)) >= _REF_MIN_LEN]
        if refs:
            codigos.update(refs)
        else:
            en_ambos = set(_CODIGO.findall(str(r["por"]).upper())) & set(
                _CODIGO.findall(str(r["origen"] or "").upper())
            )
            codigos.update(en_ambos)
    out: set[int] = set()
    for codigo in sorted(codigos):
        pat = f"%{codigo}%"
        vivo = conn.execute(
            text(
                """
                SELECT 1 FROM mod_calendar_events e JOIN inbox i ON i.id = ANY(e.source_inbox_ids)
                WHERE e.user_id = :uid AND e.origin IN ('extraction', 'module')
                  AND e.provider_status IS DISTINCT FROM 'cancelled'
                  AND (COALESCE(i.payload->>'subject', '') || ' '
                       || COALESCE(i.payload->>'body_text', i.payload->>'text', '')) ILIKE :pat
                LIMIT 1
                """
            ),
            {"uid": user_id, "pat": pat},
        ).first()
        if vivo is not None:
            continue
        out.update(
            int(x)
            for x in conn.execute(
                text(
                    """
                    SELECT i.id FROM inbox i
                    WHERE i.user_id = :uid AND i.occurred_at > NOW() - :ventana
                      AND (COALESCE(i.payload->>'subject', '') || ' '
                           || COALESCE(i.payload->>'body_text', i.payload->>'text', ''))
                          ILIKE :pat
                    """
                ),
                {"uid": user_id, "pat": pat, "ventana": _VENTANA_REFERENCIA},
            ).scalars()
        )
    return out
