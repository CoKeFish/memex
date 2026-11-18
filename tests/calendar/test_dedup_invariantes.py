"""Duplicados del calendario: lo que NO depende de que los títulos se parezcan.

La compuerta del dedup adivinaba por el texto, y cada vez que dos avisos del mismo evento se
escribieron distinto el par no se formó y nadie se enteró (el mismo curso quedó doble tres veces).
Acá se prueba la red entera:

1. dos eventos PROPIOS a la misma hora siempre son par (regla estructural);
2. una copia idéntica se confirma sin juez, también en el pasado;
3. el barrido de cada ciclo encuentra los pares vigentes que no se formaron al ingresar;
4. un evento con un posible duplicado sin decidir no se envía al calendario externo;
5. lo que quede sin decidir se mide por un camino aparte y, si se queda pegado, avisa.
"""

from __future__ import annotations

from datetime import date, time, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from memex.core.alerts import compute_alerts
from memex.db import connection
from memex.modules.calendar.dedup import PAIR_IS_CURRENT_SQL, DedupRow, mark_duplicates
from memex.modules.calendar.dedup_llm import (
    PairEventView,
    is_identical_copy,
    is_occurrence_copy,
    run_dedup_phase2,
    settle_identical,
)
from memex.modules.calendar.health import duplicate_health
from memex.modules.calendar.module import _mark_dedup, recheck_candidates
from memex.modules.calendar.sync import run_push
from memex.semantic.embedder import use_embedder
from tests.calendar.test_dedup_phase2 import FakeLLM
from tests.calendar.test_push import RecordingProvider, _seed_account

_DAY = date.today() + timedelta(days=10)
_PAST = date.today() - timedelta(days=40)


def _row(
    event_id: int,
    title: str,
    hhmm: str | None,
    *,
    commitment: str = "confirmado",
    day: date = _DAY,
    location: str = "",
    recurrence: tuple[str, ...] = (),
) -> DedupRow:
    return DedupRow(
        event_id=event_id,
        title=title,
        location=location,
        starts_on=day,
        ends_on=None,
        start_time=time.fromisoformat(hhmm) if hhmm else None,
        end_time=None,
        recurrence=recurrence,
        commitment=commitment,
    )


def _reasons(new: DedupRow, old: DedupRow) -> list[str]:
    with use_embedder(None):
        return [p.reason for p in mark_duplicates([new], [old])]


# ----- 1) dos cosas propias a la misma hora ---------------------------------------- #


def test_two_own_events_at_the_same_time_are_a_pair_whatever_they_are_called() -> None:
    a = _row(1, "Programa Intensivo - Nivel C1-2", "15:10")
    b = _row(2, "Sesión de la tarde", "15:10")
    assert _reasons(b, a) == ["own-same-slot"]
    # A media hora, o si los horarios se pisan, también.
    assert _reasons(_row(3, "Control con la doctora", "17:30"), _row(4, "Odontología", "17:00"))
    larga = DedupRow(5, "Taller", "", _DAY, None, time(9, 0), time(12, 0), commitment="confirmado")
    assert _reasons(_row(6, "Llamada con el equipo", "11:00"), larga) == ["own-same-slot"]


def test_the_rule_is_only_for_what_the_person_attends() -> None:
    clase = _row(1, "Programa Intensivo - Nivel C1-2", "15:10")
    # Un anuncio abierto a la misma hora que mi clase no es sospechoso por sí solo.
    assert _reasons(_row(2, "Webinar de finanzas", "15:10", commitment="anuncio"), clase) == []
    # Ni dos cosas mías que no se pisan, ni una sin hora.
    assert _reasons(_row(3, "Cena con Ana", "20:00"), clase) == []
    assert _reasons(_row(4, "Entrega del ensayo", None), clase) == []


def test_a_series_is_compared_on_the_day_of_the_single_event() -> None:
    clase = _row(1, "Clase de inglés", "15:10", recurrence=("RRULE:FREQ=DAILY",))
    assert _reasons(_row(2, "Cita médica", "15:30"), clase) == ["own-same-slot"]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        # 2026-09-08: tres avisos del mismo instituto, títulos a 0,84 y lugares escritos distinto.
        ("Comienzo de clases intensivo de inglés", "Comienzo de clases Intensivo"),
        # 2026-09-30: la cita programada y su recordatorio, con otro título.
        ("Te queda agendada el miércoles", "Cita con la doctora en el consultorio"),
        # 2026-10-01: dos avisos del mismo curso.
        ("Programa Intensivo - Nivel C1-2 (Centro de idiomas)", "Clase de inglés C1-2"),
    ],
)
def test_past_misses_of_the_text_gate_are_now_pairs(a: str, b: str) -> None:
    """Los casos en que la compuerta por texto falló: con la regla estructural todos son par,
    sin que haya que afinar un umbral por cada forma nueva de escribir lo mismo."""
    assert _reasons(_row(2, b, "15:10"), _row(1, a, "15:10")) != []


# ----- 2) copia idéntica: sin juez -------------------------------------------------- #


def _view(title: str, *, hhmm: str = "13:30", location: str = "") -> PairEventView:
    return PairEventView(title, _PAST, None, time.fromisoformat(hhmm), None, location, "")


def test_identical_copy_needs_no_judge() -> None:
    assert is_identical_copy(_view("Demo de medio término | CO"), _view("demo de medio termino CO"))
    assert is_identical_copy(
        _view("Demo de medio término", location="Sala 2"), _view("Demo de medio término")
    )
    assert not is_identical_copy(
        _view("Demo de medio término"), _view("Demo de medio término", hhmm="14:00")
    )
    assert not is_identical_copy(
        _view("Demo de medio término", location="Sala 2"),
        _view("Demo de medio término", location="Sala 9"),
    )
    # Un título corto no identifica a un evento: dos «Cena» distintas pueden coincidir.
    assert not is_identical_copy(_view("Cena"), _view("Cena"))


def _event(
    conn: Any,
    title: str,
    *,
    day: date = _DAY,
    hhmm: str | None = "15:10",
    commitment: str = "confirmado",
) -> int:
    return int(
        conn.execute(
            text(
                "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, starts_on, "
                "start_time, commitment) VALUES (1, '{}', :t, :d, :h, :c) RETURNING id"
            ),
            {"t": title, "d": day, "h": hhmm, "c": commitment},
        ).scalar_one()
    )


def _candidate(conn: Any, a: int, b: int, *, hours_ago: int = 0) -> None:
    conn.execute(
        text(
            "INSERT INTO mod_calendar_dedup_candidates (user_id, event_a_id, event_b_id, reason, "
            "score, created_at) VALUES (1, :a, :b, 'time+title', 1.0, "
            "NOW() - make_interval(hours => :h))"
        ),
        {"a": min(a, b), "b": max(a, b), "h": hours_ago},
    )


def _status(conn: Any, a: int, b: int) -> tuple[str, str | None]:
    row = conn.execute(
        text(
            "SELECT status, decided_by FROM mod_calendar_dedup_candidates "
            "WHERE event_a_id = :a AND event_b_id = :b"
        ),
        {"a": min(a, b), "b": max(a, b)},
    ).one()
    return str(row[0]), row[1]


def test_settle_identical_confirms_copies_even_in_the_past(conn: Any) -> None:
    a = _event(conn, "Demo de medio término | CO", day=_PAST, hhmm="13:30")
    b = _event(conn, "Demo de medio término | CO", day=_PAST, hhmm="13:30")
    c = _event(conn, "Almuerzo del equipo", day=_PAST, hhmm="13:30")
    _candidate(conn, a, b)
    _candidate(conn, a, c)
    assert settle_identical(conn, 1) == 1
    assert _status(conn, a, b) == ("confirmed", "rule")
    assert _status(conn, a, c) == ("candidate", None)  # esto sí necesita un juez


# ----- 3) todas las vías de entrada, y el barrido ----------------------------------- #


def test_any_entry_path_gets_the_rule_because_the_state_is_read_at_the_chokepoint(
    conn: Any,
) -> None:
    """Quien inserta el evento (extracción, proveedor, a mano, otro módulo) arma su fila a su
    manera y sin el estado: `_mark_dedup` lo lee de la tabla."""
    viejo = _event(conn, "Programa Intensivo - Nivel C1-2")
    nuevo = _event(conn, "Sesión de la tarde")
    sin_estado = DedupRow(nuevo, "Sesión de la tarde", "", _DAY, None, time(15, 10), None)
    with use_embedder(None):
        pairs = _mark_dedup(conn, 1, [sin_estado])
    assert [(p.a_id, p.b_id, p.reason) for p in pairs] == [(viejo, nuevo, "own-same-slot")]


def test_the_sweep_finds_live_pairs_that_were_never_formed(conn: Any) -> None:
    a = _event(conn, "Programa Intensivo - Nivel C1-2")
    b = _event(conn, "Sesión de la tarde")
    viejo_a = _event(conn, "Reunión del comité", day=_PAST)
    viejo_b = _event(conn, "Encuentro de la mesa", day=_PAST)
    with use_embedder(None):
        stats = recheck_candidates(conn, 1, live_only=True)
    assert stats["new_candidates"] == 1 and _status(conn, a, b) == ("candidate", None)
    # Lo vencido no entra al barrido de cada ciclo (para eso está `recheck` a mano).
    assert (
        conn.execute(
            text(
                "SELECT count(*) FROM mod_calendar_dedup_candidates "
                "WHERE event_a_id = :a AND event_b_id = :b"
            ),
            {"a": viejo_a, "b": viejo_b},
        ).scalar_one()
        == 0
    )


# ----- 4) no sale al calendario externo sin decidir --------------------------------- #


def _cons_with_event(title: str) -> tuple[int, int]:
    with connection() as c:
        event_id = _event(c, title)
        cons = int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_consolidated "
                    "(user_id, title, starts_on, start_time, commitment) "
                    "VALUES (1, :t, :d, '15:10', 'confirmado') RETURNING id"
                ),
                {"t": title, "d": _DAY},
            ).scalar_one()
        )
        c.execute(
            text(
                "INSERT INTO mod_calendar_event_links (user_id, consolidated_id, event_id) "
                "VALUES (1, :c, :e)"
            ),
            {"c": cons, "e": event_id},
        )
    return cons, event_id


@pytest.mark.asyncio
async def test_an_event_with_an_undecided_pair_is_held_until_it_is_decided() -> None:
    aid = _seed_account()
    _, primero = _cons_with_event("Programa Intensivo - Nivel C1-2")
    fake = RecordingProvider()
    assert (await run_push(1, aid, client=fake)).created == 1  # el primero ya está afuera

    _, segundo = _cons_with_event("Clase de inglés C1-2")
    with connection() as c:
        _candidate(c, primero, segundo)
    stats = await run_push(1, aid, client=fake)
    assert (stats.created, stats.held) == (0, 1) and len(fake.created) == 1

    # El juez dice que son distintos: ahora sí sale. (Si dijera «el mismo», se funden y el
    # segundo nunca llega al calendario de la persona.)
    with connection() as c:
        c.execute(text("UPDATE mod_calendar_dedup_candidates SET status = 'rejected'"))
    stats = await run_push(1, aid, client=fake)
    assert (stats.created, stats.held) == (1, 0)


# ----- el juez no se gasta de más ---------------------------------------------------- #


def _link(conn: Any, cons: int, event_id: int) -> None:
    conn.execute(
        text(
            "INSERT INTO mod_calendar_event_links (user_id, consolidated_id, event_id) "
            "VALUES (1, :c, :e)"
        ),
        {"c": cons, "e": event_id},
    )


@pytest.mark.asyncio
async def test_one_decision_per_pair_of_events_not_per_raw_copy() -> None:
    """«La clase» tiene tres copias crudas en su consolidado y «la cita» una: son tres pares
    candidatos, pero es UNA pregunta. El juez responde una vez y los otros dos heredan."""
    with connection() as c:
        clase, _ = _cons_with_event_in(c, "Programa Intensivo - Nivel C1-2")
        copias = [_event(c, "Programa Intensivo - Nivel C1-2") for _ in range(2)]
        for e in copias:
            _link(c, clase, e)
        primera = int(
            c.execute(
                text("SELECT min(event_id) FROM mod_calendar_event_links WHERE consolidated_id=:c"),
                {"c": clase},
            ).scalar_one()
        )
        _, cita = _cons_with_event_in(c, "Cita con la doctora")
        for e in (primera, *copias):
            _candidate(c, e, cita)
    llm = FakeLLM('{"same": false, "confidence": 0.95, "rationale": "una clase y una cita"}')
    stats = await run_dedup_phase2(1, client=llm)
    assert llm.calls == 1 and (stats.rejected, stats.inherited) == (1, 2)
    with connection() as c:
        rows = c.execute(
            text("SELECT status, decided_by FROM mod_calendar_dedup_candidates ORDER BY id")
        ).all()
    assert [tuple(r) for r in rows] == [
        ("rejected", "llm"),
        ("rejected", "rule"),
        ("rejected", "rule"),
    ]


def _cons_with_event_in(conn: Any, title: str) -> tuple[int, int]:
    event_id = _event(conn, title)
    cons = int(
        conn.execute(
            text(
                "INSERT INTO mod_calendar_consolidated "
                "(user_id, title, starts_on, start_time, commitment) "
                "VALUES (1, :t, :d, '15:10', 'confirmado') RETURNING id"
            ),
            {"t": title, "d": _DAY},
        ).scalar_one()
    )
    _link(conn, cons, event_id)
    return cons, event_id


def _current(conn: Any, a: int, b: int) -> bool:
    return bool(
        conn.execute(
            text(
                f"SELECT {PAIR_IS_CURRENT_SQL} FROM mod_calendar_events ea, mod_calendar_events eb "
                "WHERE ea.id = :a AND eb.id = :b"
            ),
            {"a": a, "b": b},
        ).scalar_one()
    )


def _series(conn: Any, title: str, rule: str, *, day: date) -> int:
    return int(
        conn.execute(
            text(
                "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, starts_on, "
                "start_time, recurrence, commitment) VALUES (1, '{}', :t, :d, '15:10', "
                "CAST(:r AS TEXT[]), 'confirmado') RETURNING id"
            ),
            {"t": title, "d": day, "r": [rule]},
        ).scalar_one()
    )


def test_a_pair_is_current_only_while_what_is_compared_has_not_passed(conn: Any) -> None:
    ended = (date.today() - timedelta(days=5)).strftime("%Y%m%d")
    vieja = _series(conn, "Ciclo anterior", f"RRULE:FREQ=DAILY;UNTIL={ended}", day=_PAST)
    vieja2 = _series(conn, "Ciclo anterior (copia)", f"RRULE:FREQ=DAILY;UNTIL={ended}", day=_PAST)
    viva = _series(conn, "Ciclo actual", "RRULE:FREQ=DAILY", day=_PAST)
    cita_pasada = _event(conn, "Cita de hace un mes", day=_PAST)
    cita_futura = _event(conn, "Cita de la otra semana")
    # Una serie contra un evento suelto se compara el día del suelto: manda su fecha.
    assert not _current(conn, viva, cita_pasada)
    assert _current(conn, viva, cita_futura) and _current(conn, cita_futura, viva)
    # Dos series: vigente salvo que las dos hayan terminado.
    assert not _current(conn, vieja, vieja2)
    assert _current(conn, vieja, viva)
    # Dos sueltos: alguno termina hoy o después.
    assert not _current(conn, cita_pasada, _event(conn, "Otra de hace un mes", day=_PAST))
    assert _current(conn, cita_pasada, cita_futura)


# ----- 5) la vara y el aviso -------------------------------------------------------- #


def test_duplicate_health_counts_what_is_undecided_and_alerts_when_stuck(conn: Any) -> None:
    assert duplicate_health(conn, 1) == {
        "undecided_pairs": 0,
        "stuck_pairs": 0,
        "unreviewed_overlaps": 0,
        "stuck_overlaps": 0,
    }
    a, b = _event(conn, "Programa Intensivo - Nivel C1-2"), _event(conn, "Sesión de la tarde")
    _candidate(conn, a, b)  # recién formado: sin decidir, pero todavía no pegado
    health = duplicate_health(conn, 1)
    assert (health["undecided_pairs"], health["stuck_pairs"]) == (1, 0)
    assert not [x for x in compute_alerts(conn, 1) if x["kind"] == "calendar-duplicates"]

    c, d = (
        _event(conn, "Taller de la mañana", hhmm="09:00"),
        _event(conn, "Mesa de trabajo", hhmm="09:00"),
    )
    _candidate(conn, c, d, hours_ago=5)
    health = duplicate_health(conn, 1)
    assert (health["undecided_pairs"], health["stuck_pairs"]) == (2, 1)
    (alert,) = [x for x in compute_alerts(conn, 1) if x["kind"] == "calendar-duplicates"]
    assert alert["severity"] == "alta" and "1 posibles duplicados" in alert["title"]


# ----- 6) el aviso suelto de una reunión que se repite ------------------------------ #

_SEMANAL = "RRULE:FREQ=WEEKLY;BYDAY=TU"
#: Un martes futuro y el siguiente: dos fechas de la misma serie semanal.
_MARTES = _DAY + timedelta(days=(1 - _DAY.weekday()) % 7)
_OTRO_MARTES = _MARTES + timedelta(days=7)


def _vista(
    title: str,
    *,
    day: date = _OTRO_MARTES,
    hhmm: str = "15:10",
    location: str = "",
    rule: str | None = None,
) -> PairEventView:
    return PairEventView(
        title, day, None, time.fromisoformat(hhmm), None, location, "", (rule,) if rule else ()
    )


def test_a_single_notice_on_a_date_of_the_series_with_its_name_and_time_is_that_date() -> None:
    serie = _vista("Reunión de la comunidad", day=_MARTES, rule=_SEMANAL, location="sala virtual")
    assert is_occurrence_copy(serie, _vista("Reunion de la Comunidad"))
    assert is_occurrence_copy(serie, _vista("Reunión de la comunidad", location="Sala virtual"))
    # Otro nombre: solo si ya se sabe que ese aviso es de esta serie.
    assert not is_occurrence_copy(serie, _vista("Reunión comunidad y aliados"))
    conocidas = {("reunioncomunidadyaliados", time(15, 10))}
    assert is_occurrence_copy(serie, _vista("Reunión comunidad y aliados"), conocidas)
    # Otra hora, otro día de la semana, otro lugar o un nombre corto: eso lo decide un juez.
    assert not is_occurrence_copy(serie, _vista("Reunión de la comunidad", hhmm="17:10"))
    assert not is_occurrence_copy(
        serie, _vista("Reunión de la comunidad", day=_OTRO_MARTES + timedelta(days=1))
    )
    assert not is_occurrence_copy(serie, _vista("Reunión de la comunidad", location="Auditorio"))
    assert not is_occurrence_copy(_vista("Clase", rule=_SEMANAL, day=_MARTES), _vista("Clase"))
    # Dos sueltos o dos series no son este caso.
    assert not is_occurrence_copy(
        _vista("Reunión de la comunidad"), _vista("Reunión de la comunidad")
    )
    assert not is_occurrence_copy(serie, _vista("Reunión de la comunidad", rule=_SEMANAL))


def _serie_con_consolidado(conn: Any, title: str) -> tuple[int, int]:
    serie = _series(conn, title, _SEMANAL, day=_MARTES)
    cons = int(
        conn.execute(
            text(
                "INSERT INTO mod_calendar_consolidated "
                "(user_id, title, starts_on, start_time, recurrence, commitment) "
                "VALUES (1, :t, :d, '15:10', CAST(:r AS TEXT[]), 'confirmado') RETURNING id"
            ),
            {"t": title, "d": _MARTES, "r": [_SEMANAL]},
        ).scalar_one()
    )
    _link(conn, cons, serie)
    return cons, serie


def test_the_weekly_notice_merges_into_the_series_without_a_judge(conn: Any) -> None:
    """La reunión de todos los martes está en la agenda como serie. Cada semana llega un aviso
    suelto: el que se llama como la serie se une solo; el que trae otro nombre espera al juez la
    primera vez y, una vez unido, los siguientes con ese nombre también se unen solos."""
    cons, serie = _serie_con_consolidado(conn, "Reunión de la comunidad")
    igual = _event(conn, "Reunión de la comunidad", day=_OTRO_MARTES, hhmm="15:10")
    variante = _event(conn, "Reunión comunidad y aliados", day=_OTRO_MARTES, hhmm="15:10")
    otra_hora = _event(conn, "Reunión de la comunidad", day=_OTRO_MARTES, hhmm="17:10")
    for e in (igual, variante, otra_hora):
        _candidate(conn, serie, e)
    assert settle_identical(conn, 1) == 1
    assert _status(conn, serie, igual) == ("confirmed", "rule")
    assert _status(conn, serie, variante) == ("candidate", None)
    assert _status(conn, serie, otra_hora) == ("candidate", None)

    # El juez (o la persona) une la variante a la serie: desde ahí ese nombre ya se conoce.
    conn.execute(
        text(
            "UPDATE mod_calendar_dedup_candidates SET status = 'confirmed', decided_by = 'llm' "
            "WHERE event_b_id = :e"
        ),
        {"e": variante},
    )
    _link(conn, cons, variante)
    siguiente = _event(
        conn, "Reunión comunidad y aliados", day=_OTRO_MARTES + timedelta(days=7), hhmm="15:10"
    )
    _candidate(conn, serie, siguiente)
    assert settle_identical(conn, 1) == 1
    assert _status(conn, serie, siguiente) == ("confirmed", "rule")


def test_a_notice_someone_said_is_not_the_series_is_not_merged_by_rule(conn: Any) -> None:
    _, serie = _serie_con_consolidado(conn, "Reunión de la comunidad")
    antes = _event(conn, "Reunión de la comunidad", day=_MARTES, hhmm="15:10")
    _candidate(conn, serie, antes)
    conn.execute(
        text(
            "UPDATE mod_calendar_dedup_candidates SET status = 'rejected', decided_by = 'manual' "
            "WHERE event_b_id = :e"
        ),
        {"e": antes},
    )
    ahora = _event(conn, "Reunión de la comunidad", day=_OTRO_MARTES, hhmm="15:10")
    _candidate(conn, serie, ahora)
    assert settle_identical(conn, 1) == 0
    assert _status(conn, serie, ahora) == ("candidate", None)


def test_a_series_is_compared_at_the_time_the_person_corrected_it_to(conn: Any) -> None:
    """La serie vino de un mensaje a las 15:10 y la persona la corrigió a las 13:10 (así quedó en
    el calendario). El aviso de la semana llega a las 13:10: es par de la serie, y si se llama
    igual se une sin juez. Contra la hora vieja del maestro nunca se habrían comparado."""
    cons, serie = _serie_con_consolidado(conn, "Reunión de la comunidad")
    conn.execute(
        text("UPDATE mod_calendar_consolidated SET start_time = '13:10' WHERE id = :c"),
        {"c": cons},
    )
    aviso = _event(conn, "Reunión de la comunidad", day=_OTRO_MARTES, hhmm="13:10")
    fila = DedupRow(aviso, "Reunión de la comunidad", "", _OTRO_MARTES, None, time(13, 10), None)
    with use_embedder(None):
        pairs = _mark_dedup(conn, 1, [fila])
    assert [(p.a_id, p.b_id) for p in pairs] == [(serie, aviso)]
    assert settle_identical(conn, 1) == 1
    assert _status(conn, serie, aviso) == ("confirmed", "rule")

    # El barrido de cada ciclo mira la serie con la misma hora.
    otro = _event(
        conn, "Reunión de la comunidad", day=_OTRO_MARTES + timedelta(days=7), hhmm="13:10"
    )
    with use_embedder(None):
        recheck_candidates(conn, 1, live_only=True)
    assert _status(conn, serie, otro) == ("candidate", None)
