"""Dedup determinista FASE 1 de calendar (ADR-015 §4): función PURA, sin DB ni LLM.

Marca PARES de eventos que podrían ser el mismo (posibles duplicados) para que la FASE 2
(desambiguación LLM por par ambiguo, diferida) los resuelva. NUNCA fusiona ni borra: ambos
eventos coexisten; acá solo se decide si forman un par candidato.

Criterio (conservador — marca de más, nunca de menos): un par es candidato si hay
**solapamiento temporal** Y (**título similar** O **lugar similar**). El solapamiento temporal
solo NO alcanza ("mismo horario ≠ mismo evento"): siempre se exige además similitud de texto.

Recalibración (2026-09-08, caso Britano): tres correos del mismo instituto produjeron «Inicio de
clases intensivo de inglés», «Comienzo de clases de inglés» e «Comienzo de clases Intensivo» el 2 de
septiembre a las 15:10 y NINGUNO llegó al juez porque los títulos daban 0,84 (< 0,85) y los lugares
estaban escritos distinto. La compuerta debe marcar DE MÁS y dejar que la FASE 2 (codex) decida:
- **Misma hora** (mismo día, `start_time` a ≤ 30 min): alcanza un texto DÉBIL — título o lugar
  ≥ `weak_text_threshold` (0,5) o UN token distintivo en común (≥ 5 letras, no numérico:
  «clases», «inglés», «vuelo»). Razón `same-start+weak-text`.
- **Mismo día, uno todo-el-día**: título ≥ `allday_title_threshold` (0,7), o DOS tokens distintivos
  en común, o UN token + lugar parecido (≥ 0,5). Razón `same-day+weak-title`.
«Dentista» vs «Cena con Ana» a la misma hora sigue sin ser par (ni texto ni tokens).

Ampliación (2026-09-30, seis registros del mismo hackathon): el parecido de título también se mide
en forma COMPACTA (solo letras y dígitos: «Hack Marathon» ≈ «HackMarathon 2026»); un nombre propio
largo (≥ 8) contenido en el otro título con fechas solapadas es par (`time+contained-name`); y si
nada de lo anterior aplica, el parecido por SIGNIFICADO (el modelo de fichas de `memex.semantic`
sobre «título. lugar», coseno ≥ 0,73) también manda el par al juez (`time+semantic`). Sin embedder
disponible, esa última señal simplemente no existe. Y dos eventos del MISMO CHAT
(`DedupRow.context`), el mismo día y a ≤ 30 min (o uno sin hora), son par aunque el título no se
parezca (`same-chat+near-start`).

Día corrido (2026-10-22, pase de abordar sin fecha impresa): sin solape temporal ninguna regla de
texto corre, y una copia con el día equivocado por uno convive con la buena. La única señal que
vale un día corrido es un CÓDIGO compartido en el título (número de vuelo o de bus, de reserva, de
pedido: `code_tokens`): dos eventos PROPIOS en días seguidos que lo comparten van al juez
(`next-day+same-code`). Un año suelto («2026») no es código.

La similitud reusa `memex.modules.contract.normalize` (casefold + colapso de whitespace) +
`difflib.SequenceMatcher` (stdlib, determinista, cero dependencias).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from difflib import SequenceMatcher

from memex.modules.calendar.recurrence import is_recurring, occurs_on
from memex.modules.contract import normalize

DEFAULT_OVERLAP_TOLERANCE = timedelta(minutes=30)
DEFAULT_EVENT_DURATION = timedelta(minutes=60)
DEFAULT_TITLE_THRESHOLD = 0.85
DEFAULT_LOCATION_THRESHOLD = 0.85
#: Texto DÉBIL que alcanza cuando la coincidencia temporal es exacta (mismo día y misma hora).
DEFAULT_WEAK_TEXT_THRESHOLD = 0.5
#: Título mínimo cuando coinciden el día pero uno de los dos es todo-el-día (sin hora que comparar).
DEFAULT_ALLDAY_TITLE_THRESHOLD = 0.7
#: Largo mínimo de un token para contar como «distintivo» («clases», «inglés»; no «de», «la»).
_DISTINCTIVE_TOKEN_LEN = 5
_TOKEN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


@dataclass(frozen=True)
class DedupRow:
    """Un evento a comparar. Fecha/hora naive; `start_time None` ⇒ sin hora (todo el día)."""

    event_id: int
    title: str
    location: str
    starts_on: date
    ends_on: date | None
    start_time: time | None
    end_time: time | None
    #: Líneas RFC 5545 del MAESTRO recurrente (vacío = evento único). Un maestro se compara
    #: PROYECTADO a la fecha del otro evento (si tiene ocurrencia ese día); dos maestros, por su
    #: primera ocurrencia y la misma regla.
    recurrence: tuple[str, ...] = ()
    #: El HILO de donde salió el evento («fuente:chat» del mensaje de origen; vacío si no es un
    #: chat). Dos citas del mismo chat, el mismo día y a media hora una de otra son casi seguro
    #: la misma aunque el título no se parezca («te queda agendada el miércoles a las 5:30» y el
    #: recordatorio «tu cita el 30 a las 5:00 pm con la doctora X»): principio 3, el mensaje
    #: pertenece a su hilo.
    context: str = ""
    #: Estado del evento para la persona (confirmado | provisional | anuncio; vacío = no se sabe).
    #: Dos eventos PROPIOS (`OWN_COMMITMENTS`) en el mismo horario son par sin mirar el texto.
    commitment: str = ""


#: Lo que la persona tiene en SU agenda: va a ir, o le hablan a ella como participante.
OWN_COMMITMENTS = frozenset({"confirmado", "provisional"})


def _series_ended_sql(alias: str) -> str:
    """¿La serie de `alias` ya terminó? (su `UNTIL` quedó atrás). Sin `UNTIL` no termina: NULL."""
    return (
        f"(to_date(substring(array_to_string({alias}.recurrence, ' ') "
        "from 'UNTIL=([0-9]{8})'), 'YYYYMMDD') < CURRENT_DATE)"
    )


#: Fragmento SQL: ¿el par de eventos `ea`/`eb` (alias de `mod_calendar_events`) sigue VIGENTE?
#: Lo usan el juez (qué pares juzgar), el envío (qué retener) y la vara (qué contar), para que
#: los tres hablen de lo mismo:
#: - dos eventos sueltos: alguno termina hoy o después;
#: - una serie y un evento suelto: se comparan EL DÍA del suelto, así que manda su fecha (una
#:   cita de hace un mes contra la clase de todos los días ya no es de hoy);
#: - dos series: vigente salvo que las dos hayan terminado.
#: Antes una serie contaba como vigente siempre, y el juez gastaba llamadas en pares de series
#: terminadas hace meses contra eventos viejos.
PAIR_IS_CURRENT_SQL = (
    "(CASE "
    "WHEN cardinality(ea.recurrence) > 0 AND cardinality(eb.recurrence) > 0 THEN "
    f"NOT (COALESCE({_series_ended_sql('ea')}, FALSE) "
    f"AND COALESCE({_series_ended_sql('eb')}, FALSE)) "
    "WHEN cardinality(ea.recurrence) > 0 THEN COALESCE(eb.ends_on, eb.starts_on) >= CURRENT_DATE "
    "WHEN cardinality(eb.recurrence) > 0 THEN COALESCE(ea.ends_on, ea.starts_on) >= CURRENT_DATE "
    "ELSE GREATEST(COALESCE(ea.ends_on, ea.starts_on), COALESCE(eb.ends_on, eb.starts_on)) "
    ">= CURRENT_DATE END)"
)


def series_time_sql(alias: str, column: str) -> str:
    """Fragmento SQL: la hora (`start_time` | `end_time`) con que se compara el evento `alias`
    (de `mod_calendar_events`). Para un MAESTRO recurrente es la de su serie tal como quedó en el
    calendario: si la persona corrigió el horario de toda la serie, los avisos nuevos llegan a la
    hora corregida, y contra la hora vieja del maestro nunca serían par."""
    return (
        f"COALESCE((SELECT k.{column} FROM mod_calendar_event_links sl "
        "JOIN mod_calendar_consolidated k ON k.id = sl.consolidated_id "
        f"WHERE sl.event_id = {alias}.id AND NOT k.deleted "
        f"AND cardinality(k.recurrence) > 0 AND cardinality({alias}.recurrence) > 0 "
        f"LIMIT 1), {alias}.{column})"
    )


#: Partes de una RRULE que dicen CUÁNDO TERMINA la serie (o cómo se cuenta la semana), no cómo se
#: repite. Dos copias de la misma clase pueden traer el fin en una sola, o escrito distinto.
_RULE_END_PARTS = ("UNTIL", "COUNT", "WKST")


def _pattern_key(rec: Sequence[str]) -> str:
    """El PATRÓN de repetición de un maestro: sus RRULE sin el fin (`UNTIL`/`COUNT`) y con las
    partes ordenadas. «Lunes a viernes hasta el 23» y «lunes a viernes» son el mismo patrón, y
    también lo son dos reglas iguales con las partes en otro orden (lo que devuelve un proveedor
    al hacer eco). Las excepciones (`EXDATE`) no cuentan: son de cada copia."""
    rules: list[str] = []
    for line in rec:
        up = str(line).strip().upper()
        if not up.startswith("RRULE"):
            continue
        parts = [p for p in up.split(":", 1)[-1].split(";") if p]
        kept = sorted(p for p in parts if p.split("=", 1)[0] not in _RULE_END_PARTS)
        rules.append(";".join(kept))
    return "|".join(sorted(rules))


def project_pair(a: DedupRow, b: DedupRow) -> tuple[DedupRow, DedupRow] | None:
    """Cómo comparar dos filas cuando alguna es un maestro recurrente:
    - ninguno recurrente → tal cual;
    - uno recurrente → si tiene ocurrencia el día del otro, se proyecta a ese día (misma hora);
      si no, NO son par;
    - ambos recurrentes → par solo si repiten con el mismo PATRÓN (`_pattern_key`: el fin de la
      serie no cuenta) y la serie que empezó antes tiene ocurrencia el día en que empieza la
      otra: se comparan ese día. Exigir la regla idéntica dejaba sin comparar dos avisos del
      mismo curso cuando solo uno decía hasta cuándo iba (2026-10-01: la clase quedó dos veces
      en el calendario)."""
    ra, rb = is_recurring(a.recurrence), is_recurring(b.recurrence)
    if not ra and not rb:
        return a, b
    if ra and rb:
        if _pattern_key(a.recurrence) != _pattern_key(b.recurrence):
            return None
        first, later = (a, b) if a.starts_on <= b.starts_on else (b, a)
        if first.starts_on != later.starts_on and not occurs_on(
            first.starts_on, first.recurrence, later.starts_on, start_time=first.start_time
        ):
            return None
        day = later.starts_on
        return (
            replace(a, starts_on=day, ends_on=None, recurrence=()),
            replace(b, starts_on=day, ends_on=None, recurrence=()),
        )
    master, single = (a, b) if ra else (b, a)
    if not occurs_on(
        master.starts_on, master.recurrence, single.starts_on, start_time=master.start_time
    ):
        return None
    projected = replace(master, starts_on=single.starts_on, ends_on=None, recurrence=())
    return (projected, single) if ra else (single, projected)


@dataclass(frozen=True)
class DedupPair:
    """Par candidato canónico (`a_id < b_id`) con la razón que lo disparó y su score."""

    a_id: int
    b_id: int
    #: 'time+title' | 'time+location' | 'same-start+weak-text' | 'same-day+weak-title' |
    #: 'same-chat+near-start' | 'time+contained-name' | 'time+semantic' | 'own-same-slot' |
    #: 'next-day+same-code'
    reason: str
    score: float


def _date_range(row: DedupRow) -> tuple[date, date]:
    return row.starts_on, row.ends_on or row.starts_on


def _is_single_day_timed(row: DedupRow) -> bool:
    return row.ends_on is None and row.start_time is not None


def _timed_interval(row: DedupRow, default_duration: timedelta) -> tuple[datetime, datetime]:
    assert row.start_time is not None  # garantizado por _is_single_day_timed
    start = datetime.combine(row.starts_on, row.start_time)
    if row.end_time is not None:
        end = datetime.combine(row.starts_on, row.end_time)
        if end <= start:  # end < start (datos raros / cruza medianoche) → duración por defecto
            end = start + default_duration
    else:
        end = start + default_duration
    return start, end


def _temporal_overlap(
    a: DedupRow,
    b: DedupRow,
    *,
    tolerance: timedelta,
    default_duration: timedelta,
    timed_only: bool = False,
) -> bool:
    """¿Se solapan en el tiempo? Días disjuntos ⇒ no. Si ambos son de un solo día CON hora,
    se refina con los intervalos horarios (± tolerancia).

    Para el caso todo-el-día / multi-día el comportamiento depende de `timed_only`:
    - `False` (dedup): alcanza con que se toquen los rangos de FECHA (marca de más a propósito; el
      dedup además exige similitud de texto, así que no genera ruido).
    - `True` (conflictos): NO cuenta como solape. Un evento todo-el-día (cumpleaños, feriado) o
      multi-día no bloquea un horario concreto, así que no "choca" con una reunión de las 10:00."""
    a_lo, a_hi = _date_range(a)
    b_lo, b_hi = _date_range(b)
    if a_lo > b_hi or b_lo > a_hi:  # rangos de fecha disjuntos
        return False

    if _is_single_day_timed(a) and _is_single_day_timed(b):
        a_start, a_end = _timed_interval(a, default_duration)
        b_start, b_end = _timed_interval(b, default_duration)
        if timed_only:
            # Choque real: dos eventos back-to-back que solo se TOCAN en el borde (una clase de
            # 10-11 y otra de 11-12) no se pisan → comparación ESTRICTA, sin tolerancia difusa.
            return a_start < b_end and b_start < a_end
        return a_start <= b_end + tolerance and b_start <= a_end + tolerance

    return not timed_only  # todo-el-día / multi-día: solape de fechas salvo que se exija hora


def temporal_overlap(
    a: DedupRow,
    b: DedupRow,
    *,
    tolerance: timedelta = DEFAULT_OVERLAP_TOLERANCE,
    default_duration: timedelta = DEFAULT_EVENT_DURATION,
    timed_only: bool = False,
) -> bool:
    """Wrapper PÚBLICO de `_temporal_overlap` (lo reusa `conflicts.py` para detectar conflictos de
    horario entre eventos consolidados, sin la similitud de texto del dedup). `timed_only=True`
    excluye los eventos todo-el-día / multi-día (no bloquean un horario → no son un conflicto)."""
    return _temporal_overlap(
        a, b, tolerance=tolerance, default_duration=default_duration, timed_only=timed_only
    )


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _compact(text: str) -> str:
    """Solo letras y dígitos, sin acentos ni mayúsculas: «Hack Marathon» y «HackMarathon 2026»
    se parecen escritos así aunque uno lleve espacio y el otro no."""
    return re.sub(r"[^a-z0-9]", "", _strip_accents(normalize(text)))


def _similarity(a: str, b: str) -> float:
    """Parecido de texto: el mayor entre el texto normalizado y su forma compacta (un nombre
    propio escrito junto o separado, con o sin el año, es el mismo nombre)."""
    plain = SequenceMatcher(None, normalize(a), normalize(b)).ratio()
    compact = SequenceMatcher(None, _compact(a), _compact(b)).ratio()
    return max(plain, compact)


#: Un nombre propio contenido en el otro título (compactos), si es largo de verdad: «hackmarathon»
#: dentro de «hackmarathonlisboa2026». Por debajo de este largo un contenido es casualidad.
_CONTAINED_MIN_LEN = 8


def _compact_contained(a: str, b: str) -> bool:
    ca, cb = _compact(a), _compact(b)
    short, long_ = (ca, cb) if len(ca) <= len(cb) else (cb, ca)
    return len(short) >= _CONTAINED_MIN_LEN and short != long_ and short in long_


#: Parecido por SIGNIFICADO (embeddings locales, `memex.semantic`) que, con solapamiento
#: temporal, alcanza para mandar el par al juez. Se mide con el modelo de FICHAS
#: (`get_ficha_embedder`) sobre «título. lugar». Calibrado contra los 490 pares que el juez ya
#: decidió (2026-10-03): entre los pares que SOLO esta señal marcaba, el modelo chico sobre títulos
#: con 0,7 dejaba pasar 6 de 9 confirmados y 11 de 45 rechazados; el de fichas sobre título+lugar
#: con 0,73 pasa 9 de 9 y 6 de 45 («Reunion de comunidad» vs «Reunion semanal» sigue colándose).
#: El lugar ayuda porque dos ferias artesanales en universidades distintas dan 0,9 por título y
#: 0,5 con el lugar. Los nombres propios escritos distinto ya los cubre `time+contained-name`.
DEFAULT_SEMANTIC_THRESHOLD = 0.73

_vec_cache: dict[tuple[int, str], list[float]] = {}


def _semantic_text(row: DedupRow) -> str:
    """Lo que se embebe de un evento: el título y, si lo hay, el lugar."""
    return f"{row.title}. {row.location}" if row.location.strip() else row.title


def _semantic_similarity(a: DedupRow, b: DedupRow) -> float:
    """Coseno de «título. lugar» con el modelo de fichas; 0 si el bloqueo semántico está apagado."""
    from memex.semantic.embedder import cosine, get_ficha_embedder

    emb = get_ficha_embedder()
    if emb is None:
        return 0.0
    vecs: list[list[float]] = []
    for text in (_semantic_text(a), _semantic_text(b)):
        key = (id(emb), normalize(text))
        vec = _vec_cache.get(key)
        if vec is None:
            vec = emb.embed([text])[0]
            if len(_vec_cache) > 4096:
                _vec_cache.clear()
            _vec_cache[key] = vec
        vecs.append(vec)
    return cosine(vecs[0], vecs[1])


def distinctive_tokens(text: str) -> frozenset[str]:
    """Tokens alfabéticos de ≥ `_DISTINCTIVE_TOKEN_LEN` letras, sin acentos ni mayúsculas
    («Comienzo de clases intensivo de inglés» → {comienzo, clases, intensivo, ingles})."""
    return frozenset(
        t
        for t in _TOKEN_RE.findall(_strip_accents(normalize(text)))
        if len(t) >= _DISTINCTIVE_TOKEN_LEN
    )


#: Dos copias del mismo evento pueden traer la hora con un corrimiento chico (la convocatoria
#: dice 08:30 «puertas» y la confirmación 09:00 «inicio»): hasta 30 min sigue siendo «misma hora».
NEAR_START_TOLERANCE = timedelta(minutes=30)


def _same_start(a: DedupRow, b: DedupRow) -> bool:
    """Mismo día y misma hora de inicio (ambos con hora), con tolerancia de `NEAR_START_TOLERANCE`.
    Caso real (2026-09-09): «[Bogotá] Full Day Hackathon: The Next Forge» 09:00 y «The Next
    Craft Bogotá» 08:30 nunca fueron par y aparecían como un CHOQUE entre sí."""
    if a.start_time is None or b.start_time is None or a.starts_on != b.starts_on:
        return False
    delta = abs(
        datetime.combine(a.starts_on, a.start_time) - datetime.combine(b.starts_on, b.start_time)
    )
    return delta <= NEAR_START_TOLERANCE


def _same_day_one_allday(a: DedupRow, b: DedupRow) -> bool:
    """Mismo día de inicio y uno de los dos sin hora (todo el día): no hay hora que comparar."""
    return a.starts_on == b.starts_on and (a.start_time is None) != (b.start_time is None)


def _own_same_slot(a: DedupRow, b: DedupRow, default_duration: timedelta) -> bool:
    """Dos eventos PROPIOS, con hora, que se pisan (empiezan a ≤ 30 min o sus horarios se
    solapan). Nadie está en dos lugares a la vez: o es el mismo evento contado dos veces, o es
    un choque real. Las dos cosas las tiene que decidir alguien; ninguna puede pasar en silencio."""
    if a.commitment not in OWN_COMMITMENTS or b.commitment not in OWN_COMMITMENTS:
        return False
    if not (_is_single_day_timed(a) and _is_single_day_timed(b)):
        return False
    return _same_start(a, b) or _temporal_overlap(
        a, b, tolerance=timedelta(0), default_duration=default_duration, timed_only=True
    )


#: Un CÓDIGO en el título: token con al menos dos dígitos y tres caracteres («4821», «AS73»,
#: «C1-2», «ORD-20931»). Un año suelto («2026») no es código: está en la mitad de los títulos.
_CODE_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_YEAR_RE = re.compile(r"(?:19|20)\d\d")
_CODE_MIN_DIGITS = 2
_CODE_MIN_LEN = 3


def code_tokens(text: str) -> frozenset[str]:
    """Los códigos de un título: número de vuelo o de bus, de reserva, de pedido («Vuelo ZZ 4821 a
    Lisboa» → {4821}; «Nivel C1-2» → {c1-2}; «Congreso 2026» → nada)."""
    out: set[str] = set()
    for t in _CODE_RE.findall(_strip_accents(normalize(text))):
        if len(t) < _CODE_MIN_LEN or sum(c.isdigit() for c in t) < _CODE_MIN_DIGITS:
            continue
        if _YEAR_RE.fullmatch(t):
            continue
        out.add(t)
    return frozenset(out)


def _adjacent_days(a: DedupRow, b: DedupRow) -> bool:
    """Los rangos de fecha no se tocan y entre el fin de uno y el inicio del otro hay UN día."""
    a_lo, a_hi = _date_range(a)
    b_lo, b_hi = _date_range(b)
    one = timedelta(days=1)
    return b_lo - a_hi == one or a_lo - b_hi == one


def _own_next_day_same_code(a: DedupRow, b: DedupRow) -> frozenset[str]:
    """Dos eventos PROPIOS en días seguidos cuyos títulos comparten un CÓDIGO. Caso real
    (2026-10-22): el pase de abordar del tramo Madrid-Lisboa no trae fecha impresa y la extracción
    le puso el día del primer tramo; «Vuelo ZZ 4821 a Lisboa» del 23 convivió con «Vuelo
    Madrid-Lisboa (Aerolinea Sur 4821)» del 24 y se copió a Google. Devuelve los códigos compartidos
    (vacío = no es par); el juez decide, como con las demás reglas."""
    if a.commitment not in OWN_COMMITMENTS or b.commitment not in OWN_COMMITMENTS:
        return frozenset()
    if not _adjacent_days(a, b):
        return frozenset()
    return code_tokens(a.title) & code_tokens(b.title)


def _pair(a: DedupRow, b: DedupRow, reason: str, score: float) -> DedupPair:
    lo, hi = (a, b) if a.event_id < b.event_id else (b, a)
    return DedupPair(a_id=lo.event_id, b_id=hi.event_id, reason=reason, score=round(score, 3))


def _evaluate_pair(
    a: DedupRow,
    b: DedupRow,
    *,
    tolerance: timedelta,
    default_duration: timedelta,
    title_threshold: float,
    location_threshold: float,
    weak_text_threshold: float = DEFAULT_WEAK_TEXT_THRESHOLD,
    allday_title_threshold: float = DEFAULT_ALLDAY_TITLE_THRESHOLD,
    semantic_threshold: float = DEFAULT_SEMANTIC_THRESHOLD,
) -> DedupPair | None:
    projected = project_pair(a, b)
    if projected is None:
        return None
    a, b = projected
    if not _temporal_overlap(a, b, tolerance=tolerance, default_duration=default_duration):
        # Sin solape no hay texto que valga, salvo un código compartido con el día corrido.
        if _own_next_day_same_code(a, b):
            return _pair(a, b, "next-day+same-code", weak_text_threshold)
        return None

    title_sim = _similarity(a.title, b.title)
    title_match = title_sim >= title_threshold

    location_sim = 0.0
    if a.location.strip() and b.location.strip():
        location_sim = _similarity(a.location, b.location)
    location_match = location_sim >= location_threshold and location_sim > 0.0

    reason: str | None = None
    score = max(title_sim, location_sim)
    if title_match or location_match:
        reason = "time+title" if title_match else "time+location"
    else:
        shared = distinctive_tokens(a.title) & distinctive_tokens(b.title)
        if _same_start(a, b) and (
            title_sim >= weak_text_threshold or location_sim >= weak_text_threshold or shared
        ):
            # Misma hora exacta + señal débil de texto: que decida el juez (FASE 2).
            reason = "same-start+weak-text"
            score = max(score, weak_text_threshold)
        elif _same_day_one_allday(a, b) and (
            title_sim >= allday_title_threshold
            or len(shared) >= 2
            or (shared and location_sim >= weak_text_threshold)
        ):
            # Mismo día, uno todo-el-día, un token distintivo en común Y el mismo lugar escrito
            # parecido («Veladas… Teatro Mayor» 19:00 vs «Concierto Veladas en el Teatro
            # Colón» todo el día): que decida el juez.
            reason = "same-day+weak-title"
            score = max(score, allday_title_threshold)
        elif (
            a.context
            and a.context == b.context
            and (_same_start(a, b) or _same_day_one_allday(a, b))
        ):
            # Mismo CHAT, mismo día y misma hora aproximada (o uno sin hora): la cita programada en
            # la conversación y su recordatorio con otro título (2026-09-30). Decide el juez.
            reason = "same-chat+near-start"
            score = max(score, weak_text_threshold)
        elif _compact_contained(a.title, b.title):
            # Un nombre propio largo dentro del otro título («Hack Marathon» / «HackMarathon
            # Lisboa 2026»), con fechas que se solapan: seis registros del mismo hackathon
            # convivían porque cada correo lo escribía distinto (2026-09-30). Decide el juez.
            reason = "time+contained-name"
            score = max(score, weak_text_threshold)
        else:
            sem = _semantic_similarity(a, b)
            if sem >= semantic_threshold:
                # Parecido por significado con solapamiento temporal: al juez.
                reason = "time+semantic"
                score = max(score, round(sem, 3))
    if reason is None and _own_same_slot(a, b, default_duration):
        # Regla ESTRUCTURAL, sin texto: todas las anteriores adivinan por el parecido de los
        # títulos, y cada vez que dos avisos del mismo evento se escribieron distinto el par no
        # se formó y nadie se enteró (tres veces con el mismo curso). Dos cosas propias a la misma
        # hora siempre van al juez: él dice si son la misma (se funden) o un choque de verdad.
        reason = "own-same-slot"
        score = max(score, weak_text_threshold)
    if reason is None:
        return None
    return _pair(a, b, reason, score)


def mark_duplicates(
    new_rows: Sequence[DedupRow],
    existing_rows: Sequence[DedupRow],
    *,
    overlap_tolerance: timedelta = DEFAULT_OVERLAP_TOLERANCE,
    default_duration: timedelta = DEFAULT_EVENT_DURATION,
    title_threshold: float = DEFAULT_TITLE_THRESHOLD,
    location_threshold: float = DEFAULT_LOCATION_THRESHOLD,
) -> list[DedupPair]:
    """Devuelve los pares candidatos de duplicado, comparando los eventos NUEVOS entre sí y
    contra los EXISTENTES (nunca existentes contra existentes — ya se compararon en su corrida).

    Pura y determinista: pares canónicos (`a_id < b_id`), ordenados por `(a_id, b_id)`.
    """
    pairs: list[DedupPair] = []

    def evaluate(a: DedupRow, b: DedupRow) -> None:
        pair = _evaluate_pair(
            a,
            b,
            tolerance=overlap_tolerance,
            default_duration=default_duration,
            title_threshold=title_threshold,
            location_threshold=location_threshold,
        )
        if pair is not None:
            pairs.append(pair)

    for i in range(len(new_rows)):
        for j in range(i + 1, len(new_rows)):
            evaluate(new_rows[i], new_rows[j])
        for existing in existing_rows:
            evaluate(new_rows[i], existing)

    pairs.sort(key=lambda p: (p.a_id, p.b_id))
    return pairs
