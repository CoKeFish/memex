"""Segunda verificación de fechas de calendar (`calendar/verify.py`): regla de los 9 meses contra
la recepción, parseo del juez y aplicación de su veredicto (fix / keep / discard / error)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal

from memex.llm import ChatMessage, LLMError, LLMResult, LLMUsage, ResponseFormat
from memex.modules.calendar.schema import CalendarEventItem
from memex.modules.calendar.verify import (
    PURPOSE,
    REASON_DEADLINE,
    REASON_FAR,
    REASON_NO_DATE,
    REASON_SAME_DAY,
    VERIFY_SYSTEM_PROMPT,
    mentions_day,
    names_any_time,
    needs_second_look,
    parse_verdict,
    review_reason,
    verify_dates,
)
from memex.modules.contract import VerifyContext

_RECEIVED = date(2026, 5, 28)


# ----- regla de disparo ------------------------------------------------------------ #


def test_needs_second_look_nine_months_either_side() -> None:
    assert needs_second_look(date(2025, 6, 5), _RECEIVED)  # ~12 meses atrás
    assert needs_second_look(date(2025, 8, 28), _RECEIVED)  # exactamente 9 meses atrás
    assert needs_second_look(date(2027, 2, 28), _RECEIVED)  # exactamente 9 meses adelante
    assert needs_second_look(date(2027, 6, 1), _RECEIVED)  # 12 meses adelante


def test_needs_second_look_inside_window_is_false() -> None:
    assert not needs_second_look(date(2026, 6, 5), _RECEIVED)  # la semana siguiente
    assert not needs_second_look(date(2025, 8, 29), _RECEIVED)  # 9 meses menos un día
    assert not needs_second_look(date(2027, 2, 27), _RECEIVED)
    assert not needs_second_look(date(2026, 1, 20), _RECEIVED)  # recap de 4 meses atrás


# ----- parseo del juez ------------------------------------------------------------- #


def test_parse_verdict_fix_and_fallbacks() -> None:
    v = parse_verdict(
        '{"verdict": "fix", "starts_on": "2026-06-05", "ends_on": null, '
        '"confidence": 0.9, "rationale": "plantilla vieja"}'
    )
    assert (v.verdict, v.starts_on, v.ends_on, v.confidence) == ("fix", date(2026, 6, 5), None, 0.9)
    assert parse_verdict("no es json").verdict == "keep"
    assert parse_verdict('{"verdict": "fix", "confidence": 0.9}').verdict == "keep"  # fix sin fecha
    assert parse_verdict('{"verdict": "raro", "confidence": 2}').confidence == 1.0


# ----- aplicación del veredicto ------------------------------------------------------ #


class _Judge:
    """LLM falso: responde `content` fijo a la pregunta del juez; falla si `error`."""

    def __init__(self, content: str, *, error: bool = False) -> None:
        self.content = content
        self.error = error
        self.calls: list[str] = []

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str | None = None,
        response_format: ResponseFormat = "text",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult:
        assert messages[0].content == VERIFY_SYSTEM_PROMPT
        self.calls.append(messages[-1].content)
        if self.error:
            raise LLMError(500, "boom")
        return LLMResult(
            content=self.content,
            model="fake",
            usage=LLMUsage(prompt_tokens=10, completion_tokens=1, total_tokens=11),
            cost_usd=Decimal("0"),
            latency_ms=1,
        )


def _ctx(llm: _Judge, text: str = "Fecha: Viernes, 5 de junio de 2025") -> VerifyContext:
    return VerifyContext(
        user_id=1,
        client_for=lambda consumer: _consumer_client(consumer, llm),
        occurred_at_by_id={7: datetime(2026, 5, 28, 15, 0, tzinfo=UTC)},
        rendered_by_id={7: text},
    )


def _consumer_client(consumer: str, llm: _Judge) -> _Judge:
    assert (
        consumer == PURPOSE
    )  # el juez pide SU consumidor (codex por registro), no el de extracción
    return llm


def _event(starts_on: date, **over: object) -> CalendarEventItem:
    base: dict[str, object] = {
        "source_inbox_ids": (7,),
        "title": "Ingeniería Demo Fest 2610",
        "starts_on": starts_on,
        "evidence": "Fecha: Viernes, 5 de junio de 2025",
    }
    base.update(over)
    return CalendarEventItem(**base)


def _cal(item: object) -> CalendarEventItem:
    assert isinstance(item, CalendarEventItem)
    return item


def _fix(starts_on: str, conf: float = 0.9) -> str:
    return json.dumps(
        {
            "verdict": "fix",
            "starts_on": starts_on,
            "ends_on": None,
            "confidence": conf,
            "rationale": "plantilla reciclada",
        }
    )


def test_far_date_is_judged_and_fixed() -> None:
    judge = _Judge(_fix("2026-06-05"))
    out = asyncio.run(verify_dates([_event(date(2025, 6, 5))], _ctx(judge)))
    assert len(judge.calls) == 1
    assert "enviado: 2026-05-28" in judge.calls[0]
    assert "Viernes, 5 de junio de 2025" in judge.calls[0]  # el juez ve el mensaje
    item = out.items[0]
    assert isinstance(item, CalendarEventItem)
    assert item.starts_on == date(2026, 6, 5)
    assert item.verification is not None
    assert (item.verification.original, item.verification.corrected) == (
        "2025-06-05",
        "2026-06-05",
    )
    assert [c.purpose for c in out.calls] == [PURPOSE]
    assert out.calls[0].metadata["applied"] == "fix"


def test_near_date_is_not_judged() -> None:
    judge = _Judge(_fix("2026-06-05"))
    out = asyncio.run(verify_dates([_event(date(2026, 6, 5))], _ctx(judge)))
    assert judge.calls == []
    assert out.calls == []
    assert out.items[0].verification is None


def test_keep_leaves_item_untouched() -> None:
    judge = _Judge('{"verdict": "keep", "confidence": 0.8, "rationale": "congreso anunciado"}')
    out = asyncio.run(verify_dates([_event(date(2027, 11, 23))], _ctx(judge)))
    assert _cal(out.items[0]).starts_on == date(2027, 11, 23)
    assert out.items[0].verification is None
    assert len(out.calls) == 1


def test_low_confidence_fix_is_kept() -> None:
    judge = _Judge(_fix("2026-06-05", conf=0.3))
    out = asyncio.run(verify_dates([_event(date(2025, 6, 5))], _ctx(judge)))
    assert _cal(out.items[0]).starts_on == date(2025, 6, 5)
    assert out.calls[0].metadata["applied"] == "keep"


def test_discard_drops_item() -> None:
    judge = _Judge('{"verdict": "discard", "confidence": 0.9, "rationale": "no es una fecha"}')
    out = asyncio.run(verify_dates([_event(date(2025, 6, 5))], _ctx(judge)))
    assert out.items == []
    assert len(out.calls) == 1


def test_llm_error_is_best_effort() -> None:
    judge = _Judge("", error=True)
    out = asyncio.run(verify_dates([_event(date(2025, 6, 5))], _ctx(judge)))
    assert _cal(out.items[0]).starts_on == date(2025, 6, 5)
    assert out.calls == []


def test_ends_on_follows_fix() -> None:
    judge = _Judge(
        json.dumps(
            {
                "verdict": "fix",
                "starts_on": "2026-06-05",
                "ends_on": "2026-06-07",
                "confidence": 0.95,
                "rationale": "año viejo",
            }
        )
    )
    out = asyncio.run(
        verify_dates([_event(date(2025, 6, 5), ends_on=date(2025, 6, 7))], _ctx(judge))
    )
    item = out.items[0]
    assert isinstance(item, CalendarEventItem)
    assert (item.starts_on, item.ends_on) == (date(2026, 6, 5), date(2026, 6, 7))


# ----- mismo día del mensaje y fechado por un plazo --------------------------------- #

_DISCARD = '{"verdict": "discard", "confidence": 0.9, "rationale": "el texto no dice cuándo"}'


def test_mentions_day_reads_today_weekday_and_written_dates() -> None:
    thursday = date(2026, 5, 28)
    assert mentions_day("Hoy presentamos la obra", thursday)
    assert mentions_day("See you in 30min for the session", thursday)
    assert mentions_day("nos vemos este JUEVES en el auditorio", thursday)
    assert mentions_day("Fecha: 28 de mayo de 2026", thursday)
    assert mentions_day("Join us on May 28th", thursday)
    assert mentions_day("Reunión 28/05 en la sala", thursday)
    assert not mentions_day("Gracias por registrarte. Te esperamos en Lisboa.", thursday)
    assert not mentions_day("El evento es el 2 de junio", thursday)


def test_review_reason_picks_the_cheap_rule() -> None:
    confirmacion = "Gracias por registrarte. Te esperamos en Lisboa."
    assert review_reason(_event(date(2025, 6, 5)), _RECEIVED, "") == REASON_FAR
    # Cae el día del mensaje, sin hora, y el texto no dice «hoy» ni ese día.
    assert review_reason(_event(_RECEIVED), _RECEIVED, confirmacion) == REASON_SAME_DAY
    # Con hora, o si el texto lo dice, pasa derecho.
    assert review_reason(_event(_RECEIVED, start_time="17:00"), _RECEIVED, confirmacion) is None
    assert review_reason(_event(_RECEIVED), _RECEIVED, "Hoy es la charla") is None
    # La cita habla de un cierre y el título es de otra cosa.
    conferencia = _event(
        date(2026, 6, 10),
        title="Conferencia anual",
        evidence="la venta de entradas cierra el 10 de junio",
    )
    assert review_reason(conferencia, _RECEIVED, "") == REASON_DEADLINE
    # Un título que YA es el plazo no se revisa.
    cierre = _event(
        date(2026, 6, 10),
        title="Cierre de inscripciones",
        evidence="la inscripción cierra el 10 de junio",
    )
    assert review_reason(cierre, _RECEIVED, "") is None


def test_deadline_is_also_seen_when_the_event_quotes_another_sentence() -> None:
    """El extractor cita «gracias por registrarte» pero fecha el evento con el día que el mensaje
    solo escribe en la frase del cierre de ventas."""
    mensaje = (
        "Thanks for registering for the hackathon! We can't wait to see you.\n"
        "The ticket window closes on Wednesday, June 10, and after that tickets won't be available."
    )
    hackathon = _event(date(2026, 6, 10), title="Hackathon", evidence="Thanks for registering")
    assert review_reason(hackathon, _RECEIVED, mensaje) == REASON_DEADLINE
    # Si otra frase también escribe ese día sin ser un plazo, la fecha tiene sustento: pasa.
    con_fecha = mensaje + "\nThe hackathon starts on June 10 at the main hall."
    assert review_reason(hackathon, _RECEIVED, con_fecha) is None
    # Y si el mensaje no escribe ese día en ninguna parte, esta regla no opina.
    otro_dia = _event(date(2026, 6, 12), title="Hackathon", evidence="Thanks for registering")
    assert review_reason(otro_dia, _RECEIVED, mensaje) is None


def test_same_day_event_whose_quote_has_no_time_is_dropped_without_judge() -> None:
    """La cita del evento no trae ninguna expresión de tiempo: la fecha es la del correo. Se
    descarta sin juez (el juez cambiaba de opinión en este caso)."""
    judge = _Judge(_DISCARD)
    ctx = _ctx(judge, text="Gracias por registrarte. Te esperamos en Lisboa.")
    ev = _event(_RECEIVED, evidence="Gracias por registrarte")
    assert review_reason(ev, _RECEIVED, "Gracias por registrarte. Te esperamos.") == REASON_NO_DATE
    out = asyncio.run(verify_dates([ev], ctx))
    assert out.items == [] and judge.calls == [] and out.calls == []


def test_same_day_event_with_some_time_in_quote_is_judged() -> None:
    """La cita trae una expresión de tiempo («próxima semana»), pero no ese día: el juez decide."""
    judge = _Judge(_DISCARD)
    ctx = _ctx(judge, text="Gracias por registrarte. Nos vemos la próxima semana en Lisboa.")
    ev = _event(_RECEIVED, evidence="Nos vemos la próxima semana en Lisboa")
    assert review_reason(ev, _RECEIVED, "Nos vemos la próxima semana") == REASON_SAME_DAY
    out = asyncio.run(verify_dates([ev], ctx))
    assert out.items == []
    assert "motivo: mismo_dia" in judge.calls[0]
    assert out.calls[0].metadata["reason"] == REASON_SAME_DAY


def test_today_said_in_more_ways_passes_without_judge() -> None:
    """«See you in 20 minutes», «we are live», «is starting now»: es hoy; pasa derecho."""
    for text in (
        "See you in 20 minutes for the session!",
        "We are live for the session",
        "The session is starting now",
        "Nos vemos en 30 minutos",
        "Empezamos en 2 horas",
        "Sesión 🔴 #ahora #live",
        "Join us, live now",
    ):
        assert mentions_day(text, _RECEIVED), text
        ev = _event(_RECEIVED, evidence=text)
        assert review_reason(ev, _RECEIVED, text) is None, text
    # «now»/«ahora» sueltos hablan de otra cosa.
    for text in (
        "Your ticket is now available.",
        "Regístrate ahora",
        "Ahora puedes mirar el video",
    ):
        assert not mentions_day(text, _RECEIVED), text


def test_names_any_time_tells_a_dated_quote_from_a_bare_one() -> None:
    for text in (
        "Gracias por registrarte",
        "Tu entrada",
        "Your ticket is now available",
        "Regístrate ahora",
        "Confirmación de inscripción al taller",
    ):
        assert not names_any_time(text), text
    for text in (
        "Nos vemos la próxima semana",
        "este viernes",
        "el 12 de octubre",
        "a las 7 pm",
        "tomorrow at 10:30",
        "this weekend",
        "la fecha la confirmamos",
        "next Monday",
    ):
        assert names_any_time(text), text


def test_reception_day_is_local_not_utc() -> None:
    """Un correo de las 19:04 (hora local) es del día 28, aunque en UTC ya sea 29: el evento que
    el extractor fechó el 28 es «mismo día» (sin fecha en la cita → descarte sin juez)."""
    judge = _Judge(_DISCARD)
    ctx = VerifyContext(
        user_id=1,
        client_for=lambda consumer: _consumer_client(consumer, judge),
        occurred_at_by_id={7: datetime(2026, 5, 29, 0, 4, tzinfo=UTC)},
        rendered_by_id={7: "Tu entrada ya está disponible."},
    )
    out = asyncio.run(verify_dates([_event(date(2026, 5, 28), evidence="Tu entrada")], ctx))
    assert out.items == [] and judge.calls == []
    # Con una expresión de tiempo en la cita, el mismo correo sí va al juez, con su día local.
    ctx2 = VerifyContext(
        user_id=1,
        client_for=lambda consumer: _consumer_client(consumer, judge),
        occurred_at_by_id={7: datetime(2026, 5, 29, 0, 4, tzinfo=UTC)},
        rendered_by_id={7: "Tu entrada para la próxima semana ya está disponible."},
    )
    ev2 = _event(date(2026, 5, 28), evidence="Tu entrada para la próxima semana")
    out2 = asyncio.run(verify_dates([ev2], ctx2))
    assert out2.items == [] and "enviado: 2026-05-28" in judge.calls[0]
