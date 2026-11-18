"""Un PLAZO no es un evento (2026-10-14).

Cuando alguien le fija a la persona una fecha límite para hacer algo («confirmá antes del 14»,
«enviá los documentos hasta el 23», «pagá antes del 9»), eso es el vencimiento de una TAREA — y el
módulo de tareas ya la registra con su `due_on`. El extractor de calendario lo convertía además en
un evento del día («Plazo para confirmar asistencia…»), que seguía en el calendario (y en Google)
aunque la tarea ya estuviera cumplida: el 14-oct apareció como «algo de hoy» un plazo que la
persona había resuelto el 7.

El prompt ya lo dice; esta es la RED determinista por si el modelo igual lo saca: un evento de
extracción SIN hora, que no es anuncio, cuyo mensaje de origen también produjo una tarea con
`due_on` = su fecha y título parecido, es el plazo de esa tarea → se marca `cancelled`
(`plazo_de_tarea`). La consolidación lo tombstonea y el push lo retira del proveedor, igual que
cualquier cancelación. Corre en el ciclo de calendario (las tareas del mismo lote pueden persistir
después que el evento, así que no puede decidirse al insertar).

El cierre de una convocatoria ABIERTA («inscripciones hasta el 12», `anuncio`) sí es un evento:
no es un plazo de la persona sino del mundo, y el radar lo muestra como oportunidad.
"""

from __future__ import annotations

import re
import unicodedata

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.logging import get_logger

_log = get_logger("memex.modules.calendar.plazos")

KIND = "plazo_de_tarea"

#: Palabras que no dicen de QUÉ es el plazo (artículos, preposiciones y el vocabulario del plazo
#: mismo): se ignoran al comparar el título del evento con el de la tarea.
_STOPWORDS = frozenset(
    [
        "a",
        "al",
        "ante",
        "con",
        "de",
        "del",
        "el",
        "en",
        "entre",
        "hacia",
        "hasta",
        "la",
        "las",
        "lo",
        "los",
        "o",
        "para",
        "por",
        "que",
        "se",
        "si",
        "sin",
        "sobre",
        "su",
        "sus",
        "un",
        "una",
        "unas",
        "unos",
        "y",
        "e",
        "u",
        "the",
        "of",
        "to",
        "for",
        "and",
        "or",
        "in",
        "on",
        "at",
        "by",
        "with",
        "plazo",
        "fecha",
        "limite",
        "vencimiento",
        "entrega",
        "entregar",
        "enviar",
        "deadline",
        "due",
        "antes",
        "mas",
        "tardar",
        "completar",
        "realizar",
        "hacer",
    ]
)
_STEM_LEN = 5


def _stems(title: str) -> set[str]:
    """Raíces (primeros 5 caracteres, sin acentos, minúsculas) de las palabras con contenido."""
    folded = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    out: set[str] = set()
    for w in re.findall(r"[a-z0-9]+", folded):
        if w in _STOPWORDS or len(w) < 4:
            continue
        out.add(w[:_STEM_LEN])
    return out


def same_matter(event_title: str, task_title: str) -> bool:
    """¿Hablan de lo mismo? Comparten al menos una palabra de contenido por su raíz («confirmar
    asistencia» ~ «confirmar si asistir»; «documentos de migración» ~ «enviar los documentos de
    migración»). La similitud de trigramas se diluía en títulos largos (0,20 en el caso real)."""
    return bool(_stems(event_title) & _stems(task_title))


def retire_task_deadlines(conn: Connection, user_id: int) -> int:
    """Marca `cancelled` los eventos que son el plazo de una tarea del mismo mensaje. Idempotente
    (lo ya cancelado no se vuelve a elegir). Devuelve cuántos retiró."""
    candidates = conn.execute(
        text(
            """
            SELECT e.id, t.id AS task_id, e.title, t.title AS task_title,
                   (SELECT min(x) FROM unnest(e.source_inbox_ids) AS x) AS inbox_id
            FROM mod_calendar_events e
            JOIN mod_tareas t
              ON t.user_id = e.user_id AND t.origin = 'extraction'
             AND t.due_on = e.starts_on AND t.source_inbox_ids && e.source_inbox_ids
            WHERE e.user_id = :uid AND e.origin = 'extraction'
              AND e.provider_status IS DISTINCT FROM 'cancelled'
              AND e.start_time IS NULL AND e.commitment <> 'anuncio'
              AND cardinality(e.recurrence) = 0
            ORDER BY e.id, t.id
            """
        ),
        {"uid": user_id},
    ).all()
    seen: set[int] = set()
    rows = []
    for row in candidates:
        if int(row[0]) in seen or not same_matter(str(row[2]), str(row[3])):
            continue
        seen.add(int(row[0]))
        rows.append(row)
    for event_id, task_id, title, task_title, inbox_id in rows:
        conn.execute(
            text(
                """
                UPDATE mod_calendar_events
                SET provider_status = 'cancelled',
                    metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object(
                        'cancelled_kind', CAST(:kind AS text),
                        'cancelled_method', CAST(:kind AS text),
                        'cancelled_task_id', CAST(:tid AS bigint),
                        'cancelled_by_inbox_id', CAST(:iid AS bigint),
                        'cancelled_at', to_jsonb(NOW()))
                WHERE id = :eid
                """
            ),
            {"kind": KIND, "tid": task_id, "iid": inbox_id, "eid": event_id},
        )
        _log.info(
            "calendar.plazo_de_tarea.retirado",
            user_id=user_id,
            event_id=int(event_id),
            task_id=int(task_id),
            title=str(title)[:80],
            task_title=str(task_title)[:80],
        )
    return len(rows)
