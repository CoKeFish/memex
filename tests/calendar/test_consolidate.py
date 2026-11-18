"""Consolidación: algoritmos puros (union-find / ganador / merge) + worker contra la DB.

Cubre: agrupamiento transitivo solo sobre confirmados, elección de ganador por prioridad,
`fill_only`, materialización estable e idempotente, fusión de grupos (tombstone), eventos
`pending` que conservan su outcome, y ecos que se linkean a su consolidado (no forman uno nuevo).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, time
from typing import Any

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.modules.calendar.consolidate import (
    ConsEvent,
    build_groups,
    merge_fields,
    pick_winner,
    run_consolidation,
    series_members,
)
from memex.modules.calendar.domain import CalendarDomainReader
from memex.relations.edges import list_edges
from tests.relations._graph_seed import calendar_participant, email_identifier, person

# ----- puro: build_groups -------------------------------------------------------- #


def test_build_groups_transitive() -> None:
    # A~B y B~C confirmados → un solo grupo {1,2,3}.
    groups = build_groups([1, 2, 3], [(1, 2), (2, 3)])
    assert groups == [[1, 2, 3]]


def test_build_groups_disjoint() -> None:
    groups = build_groups([1, 2, 3, 4], [(1, 2)])
    assert groups == [[1, 2], [3], [4]]


def test_build_groups_no_pairs_all_singletons() -> None:
    assert build_groups([5, 9, 7], []) == [[5], [7], [9]]


# ----- puro: pick_winner / merge_fields ------------------------------------------ #


def _ce(
    event_id: int,
    *,
    title: str = "Evento",
    priority_rank: int = 0,
    protected: bool = False,
    override_policy: str = "replace",
    location: str = "",
    description: str = "",
    end_time: time | None = None,
    recency: datetime | None = None,
) -> ConsEvent:
    return ConsEvent(
        event_id=event_id,
        title=title,
        starts_on=date(2026, 6, 3),
        ends_on=None,
        start_time=time(10, 0),
        end_time=end_time,
        location=location,
        description=description,
        priority_rank=priority_rank,
        protected=protected,
        override_policy=override_policy,
        recency=recency or datetime(2026, 5, 1, tzinfo=UTC),
    )


def test_pick_winner_protected_beats_rank() -> None:
    winner = pick_winner([_ce(1, priority_rank=100), _ce(2, protected=True, priority_rank=0)])
    assert winner.event_id == 2


def test_pick_winner_higher_rank() -> None:
    assert pick_winner([_ce(1, priority_rank=0), _ce(2, priority_rank=50)]).event_id == 2


def test_pick_winner_recency_tiebreak() -> None:
    older = _ce(1, recency=datetime(2026, 1, 1, tzinfo=UTC))
    newer = _ce(2, recency=datetime(2026, 5, 20, tzinfo=UTC))
    assert pick_winner([older, newer]).event_id == 2


def test_merge_fields_fill_only_fills_empty() -> None:
    winner = _ce(1, title="Cita", override_policy="fill_only", location="", end_time=None)
    other = _ce(2, location="Centro", end_time=time(11, 0))
    fields = merge_fields([winner, other])
    assert fields.winner_event_id == 1
    assert fields.location == "Centro"  # rellenó el vacío del ganador
    assert fields.end_time == time(11, 0)


def test_merge_fields_replace_keeps_winner_only() -> None:
    winner = _ce(1, title="Cita", override_policy="replace", location="")
    other = _ce(2, location="Centro")
    fields = merge_fields([winner, other])
    assert fields.location == ""  # replace NO rellena desde otros


# ----- DB: run_consolidation ----------------------------------------------------- #


def _seed(
    title: str,
    *,
    start_time: time | None = None,
    starts_on: date = date(2026, 6, 3),
    priority_rank: int = 0,
    protected: bool = False,
    override_policy: str = "replace",
    location: str = "",
    metadata: str = "{}",
) -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    """
                    INSERT INTO mod_calendar_events
                      (user_id, source_inbox_ids, title, starts_on, start_time, location,
                       priority_rank, protected, override_policy, metadata)
                    VALUES (1, ARRAY[]::bigint[], :t, :d, :st, :loc, :pr, :prot, :op,
                            CAST(:meta AS JSONB))
                    RETURNING id
                    """
                ),
                {
                    "t": title,
                    "d": starts_on,
                    "st": start_time,
                    "loc": location,
                    "pr": priority_rank,
                    "prot": protected,
                    "op": override_policy,
                    "meta": metadata,
                },
            ).scalar_one()
        )


def _pair(a: int, b: int, *, status: str) -> None:
    lo, hi = min(a, b), max(a, b)
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO mod_calendar_dedup_candidates "
                "(user_id, event_a_id, event_b_id, reason, score, status) "
                "VALUES (1, :a, :b, 'time+title', 0.9, :s)"
            ),
            {"a": lo, "b": hi, "s": status},
        )


def _seed_from_message(title: str, start_time: time, occurred_at: datetime) -> int:
    """Un evento extraído de un mensaje que llegó en `occurred_at` (la fila se inserta AHORA)."""
    with connection() as c:
        src = int(
            c.execute(
                text(
                    "INSERT INTO sources (user_id, name, type) "
                    "VALUES (1, :n, 'whatsapp') RETURNING id"
                ),
                {"n": f"wa-{title[:6]}"},
            ).scalar_one()
        )
        iid = int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    'VALUES (1, :s, :e, :o, \'{"text": "cita"}\'::jsonb) RETURNING id'
                ),
                {"s": src, "e": f"m-{title}", "o": occurred_at},
            ).scalar_one()
        )
        return int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, starts_on, "
                    "start_time) VALUES (1, ARRAY[:i]::bigint[], :t, '2026-09-30', :st) "
                    "RETURNING id"
                ),
                {"i": iid, "t": title, "st": start_time},
            ).scalar_one()
        )


def test_gana_el_mensaje_mas_nuevo_no_la_fila_mas_nueva() -> None:
    """La cita programada en el chat hace días (procesada hoy, fila más nueva) vs el recordatorio
    de hoy con otra hora (fila más vieja, mensaje más nuevo): manda el mensaje más nuevo."""
    recordatorio = _seed_from_message(
        "Cita con la doctora", time(17, 0), datetime(2026, 9, 30, 15, 18, tzinfo=UTC)
    )
    agendada = _seed_from_message(
        "Agendado para el miércoles", time(17, 30), datetime(2026, 9, 26, 20, 48, tzinfo=UTC)
    )
    _pair(recordatorio, agendada, status="confirmed")
    run_consolidation(1)
    cons = [c for c in _consolidated() if not c["deleted"]]
    assert len(cons) == 1 and cons[0]["winner_event_id"] == recordatorio
    with connection() as c:
        st = c.execute(
            text("SELECT start_time FROM mod_calendar_consolidated WHERE id = :i"),
            {"i": cons[0]["id"]},
        ).scalar_one()
    assert st == time(17, 0)


def _consolidated() -> list[dict[str, Any]]:
    with connection() as c:
        return [
            dict(r)
            for r in c.execute(
                text(
                    "SELECT id, winner_event_id, deleted, deleted_source "
                    "FROM mod_calendar_consolidated WHERE user_id = 1 ORDER BY id"
                )
            )
            .mappings()
            .all()
        ]


def _link_of(event_id: int) -> int | None:
    with connection() as c:
        val = c.execute(
            text("SELECT consolidated_id FROM mod_calendar_event_links WHERE event_id = :e"),
            {"e": event_id},
        ).first()
    return int(val[0]) if val is not None else None


def _outcome(event_id: int) -> str:
    with connection() as c:
        return str(
            c.execute(
                text("SELECT processing_outcome FROM mod_calendar_events WHERE id = :e"),
                {"e": event_id},
            ).scalar_one()
        )


def test_consolidation_singletons_each_own_consolidated() -> None:
    a = _seed("Dentista", start_time=time(9, 0))
    b = _seed("Gimnasio", start_time=time(18, 0), starts_on=date(2026, 7, 1))
    run_consolidation(1)

    cons = _consolidated()
    assert len(cons) == 2
    assert _outcome(a) == "unique"
    assert _outcome(b) == "unique"
    assert _link_of(a) != _link_of(b)


def test_consolidation_confirmed_pair_one_consolidated() -> None:
    a = _seed("Dentista", start_time=time(10, 0))
    b = _seed("Cita Sonrisalud", start_time=time(10, 0), priority_rank=10)  # b gana
    _pair(a, b, status="confirmed")
    run_consolidation(1)

    cons = [c for c in _consolidated() if not c["deleted"]]
    assert len(cons) == 1
    assert cons[0]["winner_event_id"] == b
    assert _link_of(a) == _link_of(b) == cons[0]["id"]
    assert _outcome(b) == "unique"
    assert _outcome(a) == "duplicate"

    with connection() as c:
        events = CalendarDomainReader(c, 1).events_in_range(date(2026, 6, 1), date(2026, 6, 30))
    assert len(events) == 1  # la vista consolidada muestra UN evento


def test_consolidation_manual_high_priority_wins() -> None:
    extracted = _seed("Reunión", start_time=time(15, 0), priority_rank=0)
    manual = _seed("Reunion", start_time=time(15, 0), priority_rank=100)  # manual
    _pair(extracted, manual, status="confirmed")
    run_consolidation(1)

    cons = [c for c in _consolidated() if not c["deleted"]]
    assert cons[0]["winner_event_id"] == manual


def test_consolidation_is_idempotent() -> None:
    a = _seed("Dentista", start_time=time(10, 0))
    b = _seed("Cita Sonrisalud", start_time=time(10, 0))
    _pair(a, b, status="confirmed")
    run_consolidation(1)
    cons_id_first = _link_of(a)
    run_consolidation(1)  # re-run

    cons = [c for c in _consolidated() if not c["deleted"]]
    assert len(cons) == 1  # no duplicó
    assert _link_of(a) == cons_id_first  # consolidated_id estable


def test_consolidation_merges_groups_on_new_confirmed_pair() -> None:
    a = _seed("Dentista", start_time=time(10, 0))
    b = _seed("Cita Sonrisalud", start_time=time(10, 0))
    run_consolidation(1)  # sin pares → 2 consolidados separados
    assert len([c for c in _consolidated() if not c["deleted"]]) == 2

    _pair(a, b, status="confirmed")  # ahora se confirma que son el mismo
    run_consolidation(1)

    active = [c for c in _consolidated() if not c["deleted"]]
    tombstoned = [c for c in _consolidated() if c["deleted"]]
    assert len(active) == 1
    assert len(tombstoned) == 1
    assert _link_of(a) == _link_of(b) == active[0]["id"]


def test_consolidation_pending_keeps_outcome_pending() -> None:
    a = _seed("X", start_time=time(9, 0))
    b = _seed("Y", start_time=time(9, 0))
    _pair(a, b, status="candidate")  # sin resolver por F2
    run_consolidation(1)

    assert _outcome(a) == "pending"
    assert _outcome(b) == "pending"


def test_consolidation_echo_links_to_existing_consolidated() -> None:
    # Consolidado pre-existente (como si memex lo hubiera creado y pusheado).
    with connection() as c:
        cons_id = int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_consolidated (user_id, title, starts_on) "
                    "VALUES (1, 'Evento memex', :d) RETURNING id"
                ),
                {"d": date(2026, 6, 3)},
            ).scalar_one()
        )
    echo = _seed(
        "Evento memex",
        start_time=time(10, 0),
        metadata=f'{{"memex_consolidated_id": {cons_id}}}',
    )
    run_consolidation(1)

    assert _link_of(echo) == cons_id  # se linkeó al consolidado existente
    assert _outcome(echo) == "echo"
    # No se creó un consolidado NUEVO para el eco.
    assert len(_consolidated()) == 1


def test_consolidation_echo_link_is_not_a_membership_change() -> None:
    """Con el eco linkeado, cada corrida creía que la membresía cambió y pisaba el texto que el
    LLM había enriquecido (y el push volvía a salir). El eco no es miembro: campos estables."""
    a = _seed("Hackatón", start_time=time(10, 0), priority_rank=10)
    b = _seed("Hackatón Puerto 2026", start_time=time(10, 0), location="Nave 16")
    _pair(a, b, status="confirmed")
    run_consolidation(1)
    (cons_id,) = [c["id"] for c in _consolidated()]
    with connection() as c:
        # el paso `merge` enriqueció el consolidado…
        c.execute(
            text(
                "UPDATE mod_calendar_consolidated SET title = 'Hackatón Puerto 2026', "
                "description = 'texto enriquecido', merge_signature = 'firma' WHERE id = :id"
            ),
            {"id": cons_id},
        )
    # …y Google devolvió el eco de lo que memex escribió
    _seed(
        "Hackatón Puerto 2026",
        start_time=time(10, 0),
        metadata=f'{{"memex_consolidated_id": {cons_id}}}',
    )

    run_consolidation(1)
    run_consolidation(1)

    with connection() as c:
        row = c.execute(
            text("SELECT title, description FROM mod_calendar_consolidated WHERE id = :id"),
            {"id": cons_id},
        ).first()
    assert row is not None and tuple(row) == ("Hackatón Puerto 2026", "texto enriquecido")


# ----- DB: tombstones (huérfanos / fusión / borrado del usuario, 0059) ------------ #


def _set_cancelled(event_id: int, *, cancelled: bool = True) -> None:
    with connection() as c:
        c.execute(
            text("UPDATE mod_calendar_events SET provider_status = :s WHERE id = :i"),
            {"s": "cancelled" if cancelled else "confirmed", "i": event_id},
        )


def _conflict_pendings() -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "SELECT count(*) FROM mod_calendar_conflicts "
                    "WHERE user_id = 1 AND status = 'pending'"
                )
            ).scalar_one()
        )


def test_orphan_tombstone_when_members_deleted() -> None:
    # El caso del incidente: los crudos se borraron (links en cascada) y el consolidado quedaba
    # vivo para siempre.
    a = _seed("Clase (Google)", start_time=time(8, 0))
    run_consolidation(1)
    cons_id = _link_of(a)
    with connection() as c:
        c.execute(text("DELETE FROM mod_calendar_events WHERE id = :i"), {"i": a})

    stats = run_consolidation(1)

    assert stats.orphans == 1
    row = next(r for r in _consolidated() if r["id"] == cons_id)
    assert row["deleted"] is True
    assert row["deleted_source"] == "orphaned"


@pytest.mark.usefixtures("conflicts_as_of_june")
def test_orphan_tombstone_purges_pending_conflicts() -> None:
    # Dos protegidos que chocan → conflicto pending; al quedar huérfanos ambos, la reconciliación
    # de la MISMA corrida purga el conflicto.
    a = _seed("Clase A", start_time=time(10, 0), protected=True)
    b = _seed("Turno B", start_time=time(10, 30), protected=True)
    run_consolidation(1)
    assert _conflict_pendings() == 1

    with connection() as c:
        c.execute(text("DELETE FROM mod_calendar_events WHERE id = ANY(:ids)"), {"ids": [a, b]})
    stats = run_consolidation(1)

    assert stats.orphans == 2
    assert _conflict_pendings() == 0


def test_orphan_tombstone_when_all_members_cancelled_and_revives() -> None:
    a = _seed("Reunión cancelable", start_time=time(11, 0))
    run_consolidation(1)
    cons_id = _link_of(a)

    _set_cancelled(a)
    run_consolidation(1)
    row = next(r for r in _consolidated() if r["id"] == cons_id)
    assert (row["deleted"], row["deleted_source"]) == (True, "orphaned")

    # El proveedor lo restaura → el MISMO consolidado revive (membresía idéntica: el guard de
    # estabilidad no alcanza, lo cubre el camino de revival de tombstones automáticos).
    _set_cancelled(a, cancelled=False)
    run_consolidation(1)
    row = next(r for r in _consolidated() if r["id"] == cons_id)
    assert (row["deleted"], row["deleted_source"]) == (False, None)


def test_orphan_tombstone_ignores_the_echo() -> None:
    """Un vuelo cancelado por mensaje seguía vivo sostenido por su propio eco en Google."""
    a = _seed("Vuelo cancelado por correo", start_time=time(7, 45))
    run_consolidation(1)
    cons_id = _link_of(a)
    assert cons_id is not None
    _seed(
        "Vuelo cancelado por correo",
        start_time=time(7, 45),
        metadata=f'{{"memex_consolidated_id": {cons_id}}}',
    )
    _set_cancelled(a)
    run_consolidation(1)
    row = next(r for r in _consolidated() if r["id"] == cons_id)
    assert (row["deleted"], row["deleted_source"]) == (True, "orphaned")


def test_merge_tombstone_marks_source_merge() -> None:
    a = _seed("Dentista", start_time=time(10, 0))
    b = _seed("Cita Sonrisalud", start_time=time(10, 0))
    run_consolidation(1)
    _pair(a, b, status="confirmed")
    run_consolidation(1)

    tombstoned = [c for c in _consolidated() if c["deleted"]]
    assert len(tombstoned) == 1
    assert tombstoned[0]["deleted_source"] == "merge"


def test_user_tombstone_never_resurrected() -> None:
    a = _seed("Dentista", start_time=time(10, 0))
    run_consolidation(1)
    cons_id = _link_of(a)
    assert cons_id is not None
    with connection() as c:
        c.execute(
            text(
                "UPDATE mod_calendar_consolidated SET deleted = TRUE, deleted_source = 'user' "
                "WHERE id = :i"
            ),
            {"i": cons_id},
        )

    # Reconsolidación sin cambios de membresía: sigue muerto.
    run_consolidation(1)
    row = next(r for r in _consolidated() if r["id"] == cons_id)
    assert (row["deleted"], row["deleted_source"]) == (True, "user")

    # Cambia la membresía (par confirmado suma un miembro) → se reescribe, pero NO revive.
    b = _seed("Cita Sonrisalud", start_time=time(10, 0))
    _pair(a, b, status="confirmed")
    run_consolidation(1)
    row = next(r for r in _consolidated() if r["id"] == cons_id)
    assert (row["deleted"], row["deleted_source"]) == (True, "user")


def test_consolidation_weaves_organiza_asiste_edges() -> None:
    # Smoke end-to-end del finisher: un evento raw con organizador + asistente resueltos por email →
    # run_consolidation crea el consolidado, lo linkea y teje organiza/asiste evento→identidad.
    ana = person("Ana")
    beto = person("Beto")
    email_identifier(ana, "ana@example.com")
    email_identifier(beto, "beto@example.com")
    ev = _seed("Reunión de equipo", start_time=time(15, 0))
    calendar_participant(ev, "organizer", "ana@example.com")
    calendar_participant(ev, "attendee", "beto@example.com", response_status="accepted")

    run_consolidation(1)

    cons_id = _link_of(ev)
    assert cons_id is not None
    with connection() as c:
        edges = list_edges(c, 1, producer="calendar")
    # ambas aristas nacen del consolidado (no del raw) hacia la identidad correcta
    assert all((e.src.slug, e.src.id) == ("calendar", cons_id) for e in edges)
    triples = {(e.relation_type, e.dst.slug, e.dst.id) for e in edges}
    assert triples == {
        ("organiza", "identidades:person", ana),
        ("asiste", "identidades:person", beto),
    }


def test_merge_fields_status_is_the_max_of_members() -> None:
    """El estado del consolidado es el MÁXIMO de sus miembros (una inscripción posterior confirma
    el anuncio), independiente de quién gane los campos; default anuncio."""
    from dataclasses import replace

    a = replace(_ce(1, priority_rank=100), commitment="anuncio")  # gana por rank, pero es anuncio
    b = replace(_ce(2), commitment="confirmado")
    assert merge_fields([a, b]).winner_event_id == 1
    assert merge_fields([a, b]).commitment == "confirmado"
    assert merge_fields([a, replace(_ce(3), commitment="provisional")]).commitment == "provisional"
    assert merge_fields([_ce(4)]).commitment == "anuncio"  # default


def test_merge_fields_date_only_mention_keeps_the_time_of_the_same_day() -> None:
    """La promoción más reciente («tu vuelo del 23») no le quita la hora al vuelo."""
    promo = ConsEvent(
        event_id=1,
        title="Vuelo",
        starts_on=date(2026, 6, 3),
        ends_on=None,
        start_time=None,
        end_time=None,
        location="",
        description="",
        priority_rank=0,
        protected=False,
        override_policy="replace",
        recency=datetime(2026, 5, 20, tzinfo=UTC),
    )
    reserva = _ce(2, end_time=time(18, 0), recency=datetime(2026, 5, 1, tzinfo=UTC))
    fields = merge_fields([promo, reserva])
    assert fields.winner_event_id == 1
    assert (fields.start_time, fields.end_time) == (time(10, 0), time(18, 0))


def test_correcting_the_time_of_a_whole_series_wins_over_the_master_from_a_message() -> None:
    """La serie vino de un correo con la hora mal. La persona corrige «toda la serie»: eso entra
    como un evento a mano en la primera fecha, con más rango, y su hora es la que queda. Un aviso
    suelto de otra fecha, aunque sea más reciente, no le cambia la hora a la serie."""
    semanal = ("RRULE:FREQ=WEEKLY;BYDAY=WE",)
    maestro = replace(_ce(1, title="Reunión semanal"), start_time=time(17, 30), recurrence=semanal)
    suelto = replace(
        _ce(2, title="Reunión de esta semana", recency=datetime(2026, 6, 20, tzinfo=UTC)),
        starts_on=date(2026, 6, 17),
        start_time=time(9, 0),
    )
    sin_corregir = merge_fields([maestro, suelto])
    assert sin_corregir.start_time == time(17, 30)
    assert sin_corregir.recurrence == semanal and sin_corregir.starts_on == date(2026, 6, 3)

    correccion = replace(
        _ce(3, title="Reunión semanal", priority_rank=100), start_time=time(15, 30)
    )
    corregida = merge_fields([maestro, suelto, correccion])
    assert corregida.winner_event_id == 3
    assert corregida.start_time == time(15, 30)
    assert corregida.recurrence == semanal and corregida.starts_on == date(2026, 6, 3)


def test_el_aviso_de_una_sesion_no_le_cambia_el_nombre_a_la_serie() -> None:
    """Un curso que se repite y el aviso de la sesión de hoy, que es lo más reciente y trae su
    tema y otro enlace. El aviso se suma al grupo (confirma el compromiso), pero el nombre, el
    lugar y el detalle de la serie siguen siendo los de la serie: lo del día es de ese día."""
    semanal = ("RRULE:FREQ=WEEKLY;BYDAY=WE",)
    serie = replace(
        _ce(1, title="Curso de cerámica", location="Sala A", description="Diez clases"),
        recurrence=semanal,
    )
    aviso = replace(
        _ce(
            2,
            title="Curso de cerámica — Sesión 3: esmaltes",
            location="Sala B",
            description="Hoy vemos esmaltes",
            recency=datetime(2026, 6, 17, tzinfo=UTC),
        ),
        starts_on=date(2026, 6, 17),
        commitment="confirmado",
        commitment_evidence="ya estás inscrito",
    )
    assert [m.event_id for m in series_members([serie, aviso])] == [1]
    campos = merge_fields([serie, aviso])
    assert (campos.title, campos.location, campos.description) == (
        "Curso de cerámica",
        "Sala A",
        "Diez clases",
    )
    assert campos.winner_event_id == 1
    assert campos.recurrence == semanal and campos.starts_on == date(2026, 6, 3)
    # El aviso de un día sí confirma la serie entera.
    assert (campos.commitment, campos.commitment_evidence) == ("confirmado", "ya estás inscrito")

    # Lo que la persona corrige a mano (más rango) sí nombra la serie.
    a_mano = _ce(3, title="Cerámica con Ana", priority_rank=100)
    assert merge_fields([serie, aviso, a_mano]).title == "Cerámica con Ana"
    # Sin serie en el grupo nada cambia: manda lo último que se dijo.
    assert series_members([_ce(4), aviso]) == []
    assert (
        merge_fields([_ce(4, title="Cita"), aviso]).title
        == "Curso de cerámica — Sesión 3: esmaltes"
    )


def test_un_dia_quitado_en_una_copia_de_la_serie_sigue_quitado() -> None:
    """La serie está dos veces: la copia del calendario de la persona, donde quitó un día, y un
    aviso más reciente con la misma regla. Gana el aviso por reciente, pero el día quitado no
    vuelve."""
    del_calendario = replace(
        _ce(1, title="Taller de los viernes"),
        recurrence=("EXDATE;VALUE=DATE:20260612", "RRULE:FREQ=WEEKLY;BYDAY=FR"),
    )
    aviso = replace(
        _ce(2, title="Taller de los viernes", recency=datetime(2026, 6, 20, tzinfo=UTC)),
        recurrence=("RRULE:FREQ=WEEKLY;BYDAY=FR",),
    )
    campos = merge_fields([del_calendario, aviso])
    assert campos.winner_event_id == 2
    assert campos.recurrence == ("RRULE:FREQ=WEEKLY;BYDAY=FR", "EXDATE;VALUE=DATE:20260612")
    # Si la copia que gana ya lo trae, no se repite.
    assert merge_fields([del_calendario]).recurrence == del_calendario.recurrence


def test_reescribir_una_serie_no_le_devuelve_el_dia_que_la_persona_quito() -> None:
    """La serie está en el calendario de la persona como ECO (la copia que escribió memex) y ahí
    quedó el día que quitó. Rehacer el consolidado desde sus miembros no le devuelve ese día."""
    semanal = ["RRULE:FREQ=WEEKLY;BYDAY=WE"]
    maestro = _seed("Taller de los miércoles", start_time=time(10, 0))
    with connection() as c:
        c.execute(
            text("UPDATE mod_calendar_events SET recurrence = :r WHERE id = :i"),
            {"r": semanal, "i": maestro},
        )
    run_consolidation(1)
    cons_id = _link_of(maestro)
    assert cons_id is not None
    eco = _seed(
        "Taller de los miércoles",
        start_time=time(10, 0),
        metadata=f'{{"memex_consolidated_id": {cons_id}}}',
    )
    with connection() as c:
        c.execute(
            text("UPDATE mod_calendar_events SET recurrence = :r WHERE id = :i"),
            {"r": ["EXDATE;VALUE=DATE:20260610", *semanal], "i": eco},
        )
    run_consolidation(1)  # el eco queda enlazado al consolidado, como en la vida real

    run_consolidation(1, reescribir={cons_id})

    with connection() as c:
        regla = c.execute(
            text("SELECT recurrence FROM mod_calendar_consolidated WHERE id = :i"), {"i": cons_id}
        ).scalar_one()
    assert list(regla) == [*semanal, "EXDATE;VALUE=DATE:20260610"]
