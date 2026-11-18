"""Segunda verificación de FECHAS de calendar (`CAP_VERIFY`): fase de extracción, sin DB.

Regla única y barata: un evento cuya fecha queda a **≥ `SECOND_LOOK_MONTHS` meses** (antes o
después) de la RECEPCIÓN del mensaje que lo anuncia es sospechoso y va a un juez atómico. Todo lo
demás pasa derecho, sin gasto. Un mensaje anuncia cosas de su entorno temporal; lo que cae lejos
suele ser un año copiado de una plantilla reciclada («5 de junio de 2025» en un correo de mayo de
2026), un año inventado por el extractor, o un número que no era una fecha.

El juez ve el mensaje (con su fecha de envío) y el evento extraído, y responde `keep` (la fecha es
esa, p. ej. un congreso anunciado con un año de antelación), `fix` (con la fecha correcta) o
`discard` (no hay fecha real). Solo se aplica un `fix`/`discard` con confianza ≥ `MIN_CONFIDENCE`;
ante duda o error del LLM, el item queda como vino (best-effort, se loguea). Cada corrección deja
un `VerificationNote` en el item, que `persist` cuelga de la entidad en la traza; cada llamada se
registra en `llm_calls` con `purpose="calendar_date_verify"`.

Proveedor: el juez es ARBITRAJE → consumidor propio `calendar_date_verify` del registro LLM
(`memex-llm settings set --consumer calendar_date_verify --provider codex --fallback deepseek`),
no el cliente de extracción (DeepSeek, volumen). Regla del dueño 2026-09-07.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

from memex.core.localtime import LOCAL_TZ
from memex.llm import ChatMessage, LLMError, LLMQuotaError
from memex.logging import get_logger
from memex.modules.calendar.schema import CANCELADO, CalendarEventItem
from memex.modules.contract import (
    ExtractionItem,
    VerificationNote,
    VerifyCall,
    VerifyContext,
    VerifyOutcome,
)

_log = get_logger("memex.modules.calendar.verify")

PURPOSE = "calendar_date_verify"
#: Distancia (en meses) entre la fecha del evento y la recepción del mensaje a partir de la cual
#: el evento va a segunda verificación. Decisión del dueño (2026-09-07): 9 meses, hacia atrás o
#: hacia adelante, contra la RECEPCIÓN (no contra hoy).
SECOND_LOOK_MONTHS = 9
#: Confianza mínima del juez para aplicar un `fix` o `discard`; por debajo, se conserva el item.
MIN_CONFIDENCE = 0.6
#: Tope de texto del mensaje que se le muestra al juez (el extractor vio lo mismo, entero).
_BODY_CHARS = 6000
_MAX_TOKENS = 256

#: Motivos por los que una fecha va al juez (van en el pedido y en la metadata de la llamada).
REASON_FAR = "lejos"
REASON_SAME_DAY = "mismo_dia"
REASON_DEADLINE = "plazo"
#: Resuelto SIN juez: cae el día del mensaje, sin hora, el texto no nombra ese día y la cita del
#: evento no trae ninguna expresión de tiempo: la fecha es la del correo, no la del evento.
REASON_NO_DATE = "sin_fecha"

VERIFY_SYSTEM_PROMPT = (
    "Sos un verificador de FECHAS de eventos extraídos de mensajes personales (correos y chats).\n"
    "Te paso UN mensaje con la fecha en que se envió (`enviado`), UN evento que un extractor\n"
    "sacó de ese mensaje y el `motivo` por el que su fecha se revisa:\n"
    "- 'lejos': la fecha quedó a meses de la del mensaje. Un mensaje anuncia cosas de su\n"
    "  entorno temporal.\n"
    "- 'mismo_dia': la fecha del evento es el mismo día en que se envió el mensaje, y el texto\n"
    "  no dice «hoy» ni nombra ese día. El extractor pudo haber puesto la fecha del MENSAJE\n"
    "  porque el texto no trae la del evento (una confirmación de registro, una entrada, un\n"
    "  aviso o una pregunta sobre algo cuya fecha no se dice ahí).\n"
    "- 'plazo': la fecha salió de una frase de PLAZO (cierre de venta o de inscripción, «hasta\n"
    "  el…», «último día») pero el evento lleva el nombre de otra cosa. La fecha de un plazo no\n"
    "  es la fecha del evento que el título nombra.\n\n"
    "Decidí, leyendo el mensaje:\n"
    "- 'keep': la fecha extraída es la que el mensaje realmente dice para ESE evento y tiene\n"
    "  sentido (p. ej. un congreso anunciado con mucha antelación, un recordatorio de algo\n"
    "  pasado, algo que de verdad ocurre el día del mensaje).\n"
    "- 'fix': la fecha correcta es otra y el mensaje la dice. Errores típicos: el mensaje trae\n"
    "  un año viejo copiado de una plantilla reciclada (el día de la semana que nombra no cuadra\n"
    "  con ese año); el extractor inventó el año; tomó un código o número (periodo académico,\n"
    "  referencia) como si fuera una fecha; usó la fecha de un plazo o la del propio mensaje\n"
    "  teniendo el texto la del evento. Si el texto no dice el año, el coherente es el de\n"
    "  `enviado` (o el siguiente si el mes ya pasó).\n"
    "- 'discard': el mensaje NO permite fijar una fecha concreta para ese evento (no dice\n"
    "  cuándo es, o solo trae un plazo de otra cosa).\n\n"
    "Todas las fechas de un mismo mensaje son coherentes entre sí y con `enviado`: un plazo de\n"
    "inscripción cierra poco antes de su evento, y algo que el mensaje pide HACER no puede caer\n"
    "en el pasado respecto de `enviado`. Que el día de la semana cuadre con el año escrito no\n"
    "basta si ese año deja la fecha en el pasado. Si la fecha correcta es la que ya está,\n"
    "respondé 'keep', no 'fix'.\n\n"
    "Respondé SOLO con un objeto JSON con esta forma exacta:\n"
    '{"verdict": "<keep|fix|discard>", "starts_on": "<YYYY-MM-DD|null>", '
    '"ends_on": "<YYYY-MM-DD|null>", "confidence": <0.0-1.0>, "rationale": "<motivo breve>"}\n'
    "En 'fix', `starts_on` es obligatorio (y `ends_on` solo si el evento dura varios días)."
)


def _add_months(d: date, months: int) -> date:
    """`d` corrida `months` meses (negativo hacia atrás); el día se recorta al fin de mes."""
    total = d.year * 12 + (d.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    last = [31, 29 if _leap(year) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return date(year, month, min(d.day, last))


def _leap(y: int) -> bool:
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


def needs_second_look(
    starts_on: date, received_on: date, *, months: int = SECOND_LOOK_MONTHS
) -> bool:
    """¿La fecha del evento queda a `months` meses o más (antes o después) de la recepción?"""
    return starts_on <= _add_months(received_on, -months) or starts_on >= _add_months(
        received_on, months
    )


def _fold(s: str) -> str:
    """Minúsculas y sin tildes: las reglas baratas comparan texto escrito de cualquier manera."""
    plain = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in plain if not unicodedata.combining(c))


#: «Esto pasa hoy», dicho de cualquier forma. Medido 2026-10-03 sobre el calendario real: las
#: sesiones anunciadas con «see you in 20 minutes» / «we are live» eran de hoy y la regla no las
#: reconocía, así que iban al juez (o se habrían descartado).
# «now»/«ahora» sueltos NO cuentan («now available», «regístrate ahora» hablan de otra cosa).
_TODAY_RE = re.compile(
    r"(\b(hoy|today|tonight|esta noche|esta tarde|esta manana|ahora mismo|justo ahora|right now|"
    r"en \d+ ?min(utos)?|in \d+ ?min(utes)?|en \d+ ?horas?|in \d+ ?hours?|"
    r"(is |esta )?(starting|empezando|arrancando|comenzando)( now| soon| in)?|"
    r"(live|happening|en vivo) (now|ahora)|(now|ahora) (live|en vivo)|we are live|estamos en vivo|"
    r"ya (arranco|empezo|comenzo|inicio|empezamos|arrancamos))\b"
    r"|#(ahora|now|live|envivo|en_vivo|hoy|today)\b)"
)
_MONTHS: tuple[tuple[str, ...], ...] = (
    ("enero", "ene", "january", "jan"),
    ("febrero", "feb", "february"),
    ("marzo", "mar", "march"),
    ("abril", "abr", "april", "apr"),
    ("mayo", "may"),
    ("junio", "jun", "june"),
    ("julio", "jul", "july"),
    ("agosto", "ago", "august", "aug"),
    ("septiembre", "setiembre", "sep", "sept", "september"),
    ("octubre", "oct", "october"),
    ("noviembre", "nov", "november"),
    ("diciembre", "dic", "december", "dec"),
)
_WEEKDAYS: tuple[tuple[str, ...], ...] = (
    ("lunes", "monday"),
    ("martes", "tuesday"),
    ("miercoles", "wednesday"),
    ("jueves", "thursday"),
    ("viernes", "friday"),
    ("sabado", "saturday"),
    ("domingo", "sunday"),
)
#: Cualquier expresión de tiempo (fecha, día, mes, hora, «hoy», «mañana», «próximo»): si la cita
#: del evento no trae NINGUNA, la fecha no salió del texto.
_ANY_TIME_RE = re.compile(
    r"\b(\d{1,2}[/.-]\d{1,2}|\d{4}-\d{2}-\d{2}|\d{1,2}(:\d{2})?\s*(am|pm|h|hs|hrs)|\d{1,2}:\d{2}|"
    r"manana|tomorrow|pasado manana|proxim[oa]s?|next|este|esta|this|fin de semana|weekend|"
    r"semana|week|dia|day|fecha|date|"
    + "|".join(m for ms in _MONTHS for m in ms)
    + "|"
    + "|".join(w for ws in _WEEKDAYS for w in ws)
    + r")\b"
)


def names_any_time(text: str) -> bool:
    """¿El texto trae ALGUNA expresión de tiempo (fecha, día, mes, hora, hoy, mañana…)?"""
    t = _fold(text)
    return bool(_TODAY_RE.search(t) or _ANY_TIME_RE.search(t))


def mentions_day(text: str, day: date) -> bool:
    """¿El texto dice que algo pasa `day`? Vale «hoy» (y equivalentes), el día de la semana, el
    día con su mes («7 de abril», «April 7») o la fecha en números."""
    t = _fold(text)
    if _TODAY_RE.search(t):
        return True
    weekdays = "|".join(_WEEKDAYS[day.weekday()])
    return bool(re.search(rf"\b({weekdays})\b", t)) or _names_date(t, day)


def _names_date(folded: str, day: date) -> bool:
    """¿El texto (ya sin tildes ni mayúsculas) ESCRIBE esa fecha? Día con su mes, o en números."""
    d, m = day.day, day.month
    months = "|".join(_MONTHS[m - 1])
    patterns = (
        rf"\b0?{d}(\s+de)?\s+({months})\b",
        rf"\b({months})\s+0?{d}(st|nd|rd|th)?\b",
        rf"\b0?{d}[/.-]0?{m}\b",
        rf"\b0?{m}[/.-]0?{d}\b",
        rf"\b{day.year}-{m:02d}-{d:02d}\b",
    )
    return any(re.search(p, folded) for p in patterns)


#: Frases de plazo en la cita que fechó el evento, y títulos que YA nombran un plazo o un trámite.
_DEADLINE_RE = re.compile(
    r"\b(cierra|cierran|cierre|closes?|closing|deadline|ultimo dia|last day|last chance|"
    r"ultima oportunidad|fecha limite|vence|vencen|expires?)\b"
)
_DEADLINE_TITLE_RE = re.compile(
    r"(cierre|plazo|deadline|limite|vence|vencimiento|ultimo dia|inscripci|postulaci|registro|"
    r"entrega|convocatoria|aplicaci|submission|pago|renovaci|matricula|retiro)"
)
_SENTENCE_SPLIT_RE = re.compile(r"[.!?\n]+")


def dated_by_deadline(e: CalendarEventItem, text: str = "") -> bool:
    """¿La fecha salió de una frase de plazo y el título nombra otra cosa? Dos señales: la cita
    del propio evento habla de un cierre, o TODAS las frases del mensaje que escriben esa fecha
    son de plazo (el extractor citó otra frase, pero el día solo aparece en «la venta cierra
    el…»)."""
    if _DEADLINE_TITLE_RE.search(_fold(e.title)):
        return False
    if _DEADLINE_RE.search(_fold(f"{e.evidence} {e.commitment_evidence}")):
        return True
    dated = [s for s in _SENTENCE_SPLIT_RE.split(_fold(text)) if _names_date(s, e.starts_on)]
    return bool(dated) and all(_DEADLINE_RE.search(s) for s in dated)


def review_reason(e: CalendarEventItem, received_on: date, text: str) -> str | None:
    """La regla barata: por qué esta fecha merece una segunda lectura, o None si pasa derecho.

    - `lejos`: a ≥ 9 meses de la recepción (plantilla reciclada, año inventado).
    - `sin_fecha` (se resuelve SIN juez: descarte): cae el día del mensaje, sin hora, el texto no
      dice «hoy» ni nombra ese día, y la CITA del evento no trae ninguna expresión de tiempo: la
      fecha no salió del texto, es la del correo («tu boleta ya está disponible» no es un evento
      del día en que llegó). El juez cambiaba de opinión en este caso (vara, 2026-10-02).
    - `mismo_dia`: igual, pero la cita sí trae alguna expresión de tiempo (otra fecha, «próxima
      semana»): el extractor suele poner la fecha del mensaje cuando el texto no trae la del
      evento (medido 2026-10-01: una de cada cuatro de estas estaba mal). Juez.
    - `plazo`: la fecha sale de una frase de cierre o último día (en la cita del evento, o porque
      el mensaje solo escribe ese día ahí) y el título es de otra cosa (la conferencia fechada
      con el cierre de su venta de entradas)."""
    if e.cambio == CANCELADO or not e.dated:
        return None  # no se guarda como evento: nada que verificar
    if needs_second_look(e.starts_on, received_on):
        return REASON_FAR
    if e.starts_on == received_on and e.start_time is None and not mentions_day(text, e.starts_on):
        cita = f"{e.evidence} {e.commitment_evidence}"
        return REASON_SAME_DAY if names_any_time(cita) else REASON_NO_DATE
    if dated_by_deadline(e, text):
        return REASON_DEADLINE
    return None


@dataclass(frozen=True)
class Verdict:
    verdict: str  # keep | fix | discard
    starts_on: date | None
    ends_on: date | None
    confidence: float
    rationale: str


def parse_verdict(content: str) -> Verdict:
    """Parsea la respuesta del juez. Cualquier ambigüedad → `keep` (sesgo a no tocar)."""
    keep = Verdict("keep", None, None, 0.0, "parse_fallback")
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return keep
    if not isinstance(data, dict):
        return keep
    verdict = str(data.get("verdict") or "keep").strip().lower()
    if verdict not in ("keep", "fix", "discard"):
        verdict = "keep"
    try:
        conf = max(0.0, min(1.0, float(data.get("confidence") or 0.0)))
    except (TypeError, ValueError):
        conf = 0.0
    starts_on = _parse_date(data.get("starts_on"))
    ends_on = _parse_date(data.get("ends_on"))
    if verdict == "fix" and starts_on is None:
        return Verdict("keep", None, None, conf, "fix_without_date")
    return Verdict(verdict, starts_on, ends_on, conf, str(data.get("rationale") or ""))


def _parse_date(v: object) -> date | None:
    if not isinstance(v, str) or not v.strip():
        return None
    try:
        return date.fromisoformat(v.strip()[:10])
    except ValueError:
        return None


def _received_on(e: CalendarEventItem, ctx: VerifyContext) -> date | None:
    """Día LOCAL de la recepción más tardía de los mensajes citados (None si no se conoce). Local,
    porque es el día que vio el extractor (`ts`): un correo de las 19:00 es de ese día, no del
    siguiente en UTC."""
    stamps: list[datetime] = [
        ctx.occurred_at_by_id[i] for i in e.source_inbox_ids if i in ctx.occurred_at_by_id
    ]
    if not stamps:
        return None
    last = max(stamps)
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    return last.astimezone(LOCAL_TZ).date()


def _message_text(e: CalendarEventItem, ctx: VerifyContext) -> str:
    return "\n\n".join(ctx.rendered_by_id.get(i, "") for i in e.source_inbox_ids).strip()


def _user_content(e: CalendarEventItem, ctx: VerifyContext, received: date, reason: str) -> str:
    text = _message_text(e, ctx)
    if len(text) > _BODY_CHARS:
        text = text[:_BODY_CHARS] + " […]"
    event = {
        "title": e.title,
        "starts_on": e.starts_on.isoformat(),
        "ends_on": e.ends_on.isoformat() if e.ends_on else None,
        "evidence": e.evidence,
    }
    return (
        f"enviado: {received.isoformat()}\n"
        f"motivo: {reason}\n"
        f"evento extraído: {json.dumps(event, ensure_ascii=False)}\n\n"
        f"mensaje:\n{text}"
    )


async def verify_dates(items: Sequence[ExtractionItem], ctx: VerifyContext) -> VerifyOutcome:
    """Segunda verificación de calendar: solo los eventos que la regla barata marca
    (`review_reason`: lejos, mismo día sin que el texto lo diga, fechado por un plazo) van al
    juez; el resto pasa igual. Devuelve los items resultantes + las llamadas LLM para registrar."""
    out: list[ExtractionItem] = []
    calls: list[VerifyCall] = []
    llm = None  # perezoso: solo se construye si algún evento cae en la regla
    for it in items:
        if not isinstance(it, CalendarEventItem):
            out.append(it)
            continue
        received = _received_on(it, ctx)
        reason = (
            review_reason(it, received, _message_text(it, ctx)) if received is not None else None
        )
        if received is None or reason is None:
            out.append(it)
            continue
        inbox_id = it.source_inbox_ids[0] if it.source_inbox_ids else None
        if reason == REASON_NO_DATE:
            # Determinista, sin juez: la fecha es la del correo, no la del evento.
            _log.info(
                "calendar.verify.discarded_no_date",
                inbox_id=inbox_id,
                title=it.title,
                starts_on=it.starts_on.isoformat(),
            )
            continue
        msgs = [
            ChatMessage("system", VERIFY_SYSTEM_PROMPT),
            ChatMessage("user", _user_content(it, ctx, received, reason)),
        ]
        if llm is None:
            llm = ctx.client_for(PURPOSE)
        try:
            result = await llm.complete(
                msgs, response_format="json_object", temperature=0.0, max_tokens=_MAX_TOKENS
            )
        except LLMQuotaError:
            raise  # saldo agotado: que aborte el run, como en extracción
        except LLMError as exc:
            _log.warning(
                "calendar.verify.llm_error", inbox_id=inbox_id, title=it.title, error=str(exc)
            )
            out.append(it)  # best-effort: sin juez, el item queda como vino
            continue
        verdict = parse_verdict(result.content)
        applied = verdict.verdict if verdict.confidence >= MIN_CONFIDENCE else "keep"
        if applied == "fix" and verdict.starts_on == it.starts_on and verdict.ends_on == it.ends_on:
            applied = "keep"  # un 'fix' que no cambia nada es un keep (metadata honesta)
        calls.append(
            VerifyCall(
                purpose=PURPOSE,
                result=result,
                inbox_id=inbox_id,
                metadata={
                    "title": it.title,
                    "starts_on": it.starts_on.isoformat(),
                    "received_on": received.isoformat(),
                    "reason": reason,
                    "verdict": verdict.verdict,
                    "applied": applied,
                    "confidence": verdict.confidence,
                },
            )
        )
        _log.info(
            "calendar.verify.judged",
            inbox_id=inbox_id,
            title=it.title,
            starts_on=it.starts_on.isoformat(),
            received_on=received.isoformat(),
            verdict=verdict.verdict,
            applied=applied,
            confidence=verdict.confidence,
            rationale=verdict.rationale,
        )
        if applied == "discard":
            continue
        if (
            applied == "fix"
            and verdict.starts_on is not None
            and (verdict.starts_on != it.starts_on or verdict.ends_on != it.ends_on)
        ):
            note = VerificationNote(
                field="starts_on",
                original=it.starts_on.isoformat(),
                corrected=verdict.starts_on.isoformat(),
                rationale=verdict.rationale,
                confidence=verdict.confidence,
            )
            out.append(
                it.model_copy(
                    update={
                        "starts_on": verdict.starts_on,
                        "ends_on": verdict.ends_on,
                        "verification": note,
                    }
                )
            )
            continue
        out.append(it)
    return VerifyOutcome(items=out, calls=calls)
