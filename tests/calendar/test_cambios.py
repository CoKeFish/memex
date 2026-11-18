"""Cambios por mensaje (2026-10-14): un correo que cancela o reemplaza un compromiso retira la
versión anterior que otro correo dejó en el calendario — por referencia, por hilo o (solo al
cancelar) por fecha + título parecido; nunca lo que llegó DESPUÉS del cambio."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import text

from memex.db import connection
from memex.llm import LLMClient
from memex.modules.calendar.consolidate import run_consolidation
from memex.modules.calendar.module import CalendarModule
from memex.modules.calendar.schema import (
    SIN_FECHA,
    CalendarEventItem,
    normalize_cambio,
    normalize_referencia,
    normalize_referencias,
)
from memex.modules.contract import ModuleContext

_T0 = datetime(2026, 10, 8, 12, 0, tzinfo=UTC)
_VIAJE = date.today() + timedelta(days=30)


def _source() -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO sources (user_id, name, type) VALUES (1, :n, 'imap') RETURNING id"
                ),
                {"n": f"imap-{uuid4().hex[:6]}"},
            ).scalar_one()
        )


def _mail(
    src: int,
    *,
    subject: str,
    body: str,
    at: datetime,
    message_id: str | None = None,
    in_reply_to: str | None = None,
    sender: str = "noreply@agencia.test",
) -> int:
    payload: dict[str, Any] = {
        "subject": subject,
        "body_text": body,
        "from": {"name": "Agencia", "email": sender},
        "message_id": f"<{message_id or uuid4().hex}@agencia.test>",
    }
    if in_reply_to:
        payload["in_reply_to"] = f"<{in_reply_to}@agencia.test>"
        payload["references"] = [f"<{in_reply_to}@agencia.test>"]
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    "VALUES (1, :s, :e, :o, CAST(:p AS JSONB)) RETURNING id"
                ),
                {"s": src, "e": uuid4().hex, "o": at, "p": json.dumps(payload)},
            ).scalar_one()
        )


def _persist(inbox_id: int, *items: CalendarEventItem) -> int:
    async def run() -> int:
        with connection() as conn:
            ctx = ModuleContext(
                user_id=1,
                conn=conn,
                llm=cast(LLMClient, None),
                deps={},
                summary_id=None,
                inbox_ids=(inbox_id,),
            )
            return await CalendarModule().persist(ctx, list(items))

    return asyncio.run(run())


def _item(inbox_id: int, title: str, **kw: Any) -> CalendarEventItem:
    kw.setdefault("starts_on", _VIAJE)
    return CalendarEventItem(source_inbox_ids=(inbox_id,), title=title, evidence=title, **kw)


def _events(inbox_id: int) -> list[dict[str, Any]]:
    with connection() as c:
        return [
            dict(r)
            for r in c.execute(
                text(
                    "SELECT id, title, starts_on, ends_on, provider_status AS ps, metadata "
                    "FROM mod_calendar_events WHERE user_id = 1 AND :i = ANY(source_inbox_ids) "
                    "ORDER BY id"
                ),
                {"i": inbox_id},
            ).mappings()
        ]


# ----- puro ---------------------------------------------------------------------- #


def test_normaliza_cambio_y_referencia() -> None:
    assert normalize_cambio("cancelled") == "cancelado"
    assert normalize_cambio("Rescheduled") == "reprogramado"
    assert normalize_cambio(None) == "nuevo"
    assert normalize_cambio("lo que sea") == "nuevo"
    assert normalize_referencia(" 100200300500 ") == "100200300500"
    assert normalize_referencia("HZKTWQ") == "HZKTWQ"
    assert normalize_referencia("A1B2C") == "A1B2C"
    assert normalize_referencia("hola") is None, "una palabra suelta no identifica nada"
    assert normalize_referencia("null") is None
    assert normalize_referencia("x" * 70) is None
    assert normalize_referencias(["187603", "187606", "HM-BED-X1", "hm-bed-x1", "no"]) == (
        "187603",
        "187606",
        "HM-BED-X1",
    )
    assert normalize_referencias("HZKTWQ, 7HZKTW") == ("HZKTWQ", "7HZKTW")
    assert normalize_referencias(None) == ()


def test_item_acepta_referencia_singular_y_cancelado_sin_fecha() -> None:
    """El modelo puede mandar `referencia` (uno) o `referencias` (lista); un cancelado puede venir
    sin fecha y no se descarta (lleva SIN_FECHA, `dated` False)."""
    one = CalendarEventItem.model_validate(
        {"source_inbox_ids": [1], "title": "x", "starts_on": "2026-10-20", "referencia": "HZKTWQ"}
    )
    assert one.referencias == ("HZKTWQ",) and one.dated
    canc = CalendarEventItem.model_validate(
        {
            "source_inbox_ids": [1],
            "title": "Reserva cancelada",
            "starts_on": None,
            "cambio": "cancelled",
        }
    )
    assert canc.cambio == "cancelado" and canc.starts_on == SIN_FECHA and not canc.dated
    try:
        CalendarEventItem.model_validate({"source_inbox_ids": [1], "title": "x", "starts_on": None})
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("un evento común sin fecha sigue siendo inválido")


# ----- DB ------------------------------------------------------------------------ #


def test_cancelacion_por_referencia_retira_los_vuelos_y_el_consolidado() -> None:
    src = _source()
    confirm = _mail(src, subject="Tu viaje está confirmado", body="Reserva 100200300500 …", at=_T0)
    _persist(
        confirm,
        _item(confirm, "Vuelo a Lisboa", commitment="confirmado"),
        _item(confirm, "Vuelo de regreso", starts_on=_VIAJE + timedelta(days=10)),
    )
    run_consolidation(1)
    ids = [e["id"] for e in _events(confirm)]
    assert len(ids) == 2

    cancel = _mail(
        src,
        subject="Tu solicitud de compra fue cancelada",
        body="Reserva 100200300500. La solicitud fue cancelada; te devolveremos los cargos.",
        at=_T0 + timedelta(minutes=10),
    )
    n = _persist(
        cancel, _item(cancel, "Viaje cancelado", cambio="cancelado", referencias=["100200300500"])
    )

    assert n == 2  # lo que cambió cuenta como hecho extraído
    assert _events(cancel) == [], "el item cancelado no se guarda como evento"
    rows = _events(confirm)
    assert [r["ps"] for r in rows] == ["cancelled", "cancelled"]
    assert rows[0]["metadata"]["cancelled_by_inbox_id"] == cancel
    assert rows[0]["metadata"]["cancelled_method"] == "referencia"
    run_consolidation(1)
    with connection() as c:
        cons = c.execute(
            text(
                "SELECT c.deleted, c.deleted_source FROM mod_calendar_consolidated c "
                "JOIN mod_calendar_event_links l ON l.consolidated_id = c.id "
                "WHERE l.event_id = ANY(:ids)"
            ),
            {"ids": ids},
        ).all()
    assert cons and all(d and ds == "orphaned" for d, ds in cons), "sin miembros vivos → tombstone"


def test_cancelacion_sin_fecha_funciona_por_referencia() -> None:
    """El aviso «tu reserva fue cancelada» casi nunca repite la fecha del vuelo."""
    src = _source()
    confirm = _mail(src, subject="Confirmado", body="Reserva 555000111 confirmada", at=_T0)
    _persist(confirm, _item(confirm, "Vuelo"))
    cancel = _mail(
        src, subject="Cancelada", body="Reserva 555000111 cancelada", at=_T0 + timedelta(hours=2)
    )
    n = _persist(
        cancel,
        CalendarEventItem.model_validate(
            {
                "source_inbox_ids": [cancel],
                "title": "Reserva cancelada",
                "starts_on": None,
                "cambio": "cancelado",
                "referencias": ["555000111"],
            }
        ),
    )
    assert n == 1 and _events(cancel) == []
    assert _events(confirm)[0]["ps"] == "cancelled"


def test_reprogramado_reemplaza_la_version_anterior() -> None:
    src = _source()
    first = _mail(src, subject="Tu estadía", body="Referencia HM-BED-X1 · 24 al 29", at=_T0)
    _persist(first, _item(first, "Estadía en el hostel", ends_on=_VIAJE + timedelta(days=5)))
    update = _mail(
        src,
        subject="Cambio en tu estadía",
        body="Referencia HM-BED-X1. Ignorá la confirmación anterior: ahora 24 al 30.",
        at=_T0 + timedelta(days=4),
    )
    _persist(
        update,
        _item(
            update,
            "Estadía en el hostel",
            ends_on=_VIAJE + timedelta(days=6),
            cambio="reprogramado",
            referencias=["HM-BED-X1"],
        ),
    )
    old = _events(first)
    new = _events(update)
    assert old[0]["ps"] == "cancelled" and old[0]["metadata"]["cancelled_kind"] == "reprogramado"
    assert (
        len(new) == 1 and new[0]["ps"] is None and new[0]["ends_on"] == _VIAJE + timedelta(days=6)
    )


def test_reprogramado_solo_toca_la_pieza_parecida() -> None:
    """El correo que corrige la estadía también nombra el evento al que se va (misma referencia):
    el evento no cambió y no se cancela; un `cancelado` de la reserva sí se lleva todo."""
    src = _source()
    first = _mail(src, subject="Tu estadía", body="Referencia HM-BED-X2 · estadía y evento", at=_T0)
    _persist(
        first,
        _item(first, "Estadía en el hostel del puerto", ends_on=_VIAJE + timedelta(days=5)),
        _item(first, "Hackatón Puerto", starts_on=_VIAJE + timedelta(days=1)),
    )
    update = _mail(
        src,
        subject="Cambio",
        body="Referencia HM-BED-X2: ahora hasta el 30",
        at=_T0 + timedelta(days=1),
    )
    _persist(
        update,
        _item(
            update,
            "Alojamiento en el hostel del puerto",
            ends_on=_VIAJE + timedelta(days=6),
            cambio="reprogramado",
            referencias=["HM-BED-X2"],
        ),
    )
    by_title = {e["title"]: e["ps"] for e in _events(first)}
    assert by_title["Estadía en el hostel del puerto"] == "cancelled"
    assert by_title["Hackatón Puerto"] is None

    cancel = _mail(
        src, subject="Cancelado", body="Referencia HM-BED-X2 cancelada", at=_T0 + timedelta(days=2)
    )
    _persist(
        cancel, _item(cancel, "Reserva cancelada", cambio="cancelado", referencias=["HM-BED-X2"])
    )
    assert {e["ps"] for e in _events(first)} == {"cancelled"}
    assert _events(update)[0]["ps"] == "cancelled"


def test_llegada_tardia_nace_cancelada() -> None:
    """Los mensajes no siempre se procesan en orden (la carpeta de enviados entró después): un
    correo ANTERIOR a la emisión definitiva, procesado después, traía el itinerario viejo y lo
    volvía a poner en el calendario. Nace cancelado si ya hay un cambio posterior sobre su
    referencia: cualquier pieza si fue `cancelado`, solo las parecidas si fue `reprogramado`."""
    src = _source()
    first = _mail(
        src, subject="Reserva pendiente", body="Localizador ZZ9K7Q, regreso 3 nov", at=_T0
    )
    _persist(
        first,
        _item(
            first,
            "Vuelo Lima - Bogotá",
            starts_on=_VIAJE + timedelta(days=11),
            referencias=["ZZ9K7Q"],
        ),
    )
    final = _mail(
        src,
        subject="Tiquetes emitidos",
        body="Localizador ZZ9K7Q: regreso 2 nov",
        at=_T0 + timedelta(hours=2),
    )
    _persist(
        final,
        _item(
            final,
            "Vuelo Lima - Bogotá (Aerosur 11)",
            starts_on=_VIAJE + timedelta(days=10),
            cambio="reprogramado",
            referencias=["ZZ9K7Q"],
        ),
    )
    assert _events(first)[0]["ps"] == "cancelled"

    # Llega (tarde) el correo del dueño de las 08:41 con el itinerario viejo: nace cancelado.
    late = _mail(
        src,
        subject="Estado de mi reserva",
        body="Localizador ZZ9K7Q, ¿qué falta?",
        at=_T0 + timedelta(hours=1),
    )
    n = _persist(
        late,
        _item(
            late,
            "Vuelo LIM-BOG (AS0294)",
            starts_on=_VIAJE + timedelta(days=11),
            referencias=["ZZ9K7Q"],
        ),
        _item(
            late,
            "Cena con el equipo",
            starts_on=_VIAJE + timedelta(days=12),
            referencias=["ZZ9K7Q"],
        ),
    )
    rows = {e["title"]: e for e in _events(late)}
    assert rows["Vuelo LIM-BOG (AS0294)"]["ps"] == "cancelled"
    assert rows["Vuelo LIM-BOG (AS0294)"]["metadata"]["cancelled_method"] == "llegada_tardia"
    assert rows["Vuelo LIM-BOG (AS0294)"]["metadata"]["cancelled_by_inbox_id"] == final
    assert rows["Cena con el equipo"]["ps"] is None, "otra pieza: un reprogramado no la toca"
    assert n == 3  # dos insertados + uno tachado al nacer

    # Si el cambio posterior fue una CANCELACIÓN de la reserva, toda pieza tardía nace cancelada.
    cancel = _mail(
        src, subject="Cancelada", body="Localizador ZZ9K7Q cancelado", at=_T0 + timedelta(hours=3)
    )
    _persist(cancel, _item(cancel, "Reserva cancelada", cambio="cancelado", referencias=["ZZ9K7Q"]))
    late2 = _mail(
        src, subject="Pregunta", body="Sobre ZZ9K7Q", at=_T0 + timedelta(hours=2, minutes=30)
    )
    _persist(
        late2, _item(late2, "Traslado al aeropuerto", starts_on=_VIAJE, referencias=["ZZ9K7Q"])
    )
    assert _events(late2)[0]["ps"] == "cancelled"


def test_un_cambio_anterior_al_evento_no_lo_toca() -> None:
    """Backfill / reproceso: un correo de cancelación que llegó ANTES del que confirma no puede
    cancelar lo que vino después (la referencia coincide igual)."""
    src = _source()
    cancel = _mail(src, subject="Cancelada", body="Reserva 777000111", at=_T0)
    confirm = _mail(
        src, subject="Confirmada", body="Reserva 777000111", at=_T0 + timedelta(hours=1)
    )
    _persist(confirm, _item(confirm, "Vuelo"))
    _persist(cancel, _item(cancel, "Vuelo", cambio="cancelado", referencias=["777000111"]))
    assert _events(confirm)[0]["ps"] is None


def test_cancelacion_por_hilo_y_por_fecha_titulo() -> None:
    src = _source()
    # por hilo: la respuesta cita el message_id del que trajo la cita
    root = _mail(
        src, subject="Cita", body="Cita de control el mes que viene", at=_T0, message_id="raiz"
    )
    _persist(root, _item(root, "Cita de control", starts_on=_VIAJE + timedelta(days=1)))
    reply = _mail(
        src,
        subject="Re: Cita",
        body="Lamentamos informarle que su cita fue cancelada.",
        at=_T0 + timedelta(days=1),
        in_reply_to="raiz",
    )
    _persist(
        reply,
        _item(reply, "Cita cancelada", cambio="cancelado", starts_on=_VIAJE + timedelta(days=1)),
    )
    assert _events(root)[0]["ps"] == "cancelled"
    assert _events(root)[0]["metadata"]["cancelled_method"] == "hilo"

    # por fecha + título parecido: sin referencia ni hilo
    a = _mail(src, subject="Taller", body="Taller de cerámica el sábado", at=_T0)
    _persist(a, _item(a, "Taller de cerámica", starts_on=_VIAJE + timedelta(days=2)))
    b = _mail(
        src,
        subject="Taller suspendido",
        body="El taller de cerámica queda cancelado",
        at=_T0 + timedelta(days=2),
    )
    _persist(
        b,
        _item(
            b,
            "Taller de cerámica cancelado",
            cambio="cancelado",
            starts_on=_VIAJE + timedelta(days=2),
        ),
    )
    assert _events(a)[0]["ps"] == "cancelled"
    assert _events(a)[0]["metadata"]["cancelled_method"] == "fecha_titulo"

    # otra fecha → no se toca
    c1 = _mail(src, subject="Charla", body="Charla el viernes", at=_T0)
    _persist(c1, _item(c1, "Charla de cerámica", starts_on=_VIAJE + timedelta(days=3)))
    c2 = _mail(src, subject="Cancelada", body="La charla fue cancelada", at=_T0 + timedelta(days=2))
    _persist(
        c2,
        _item(c2, "Charla de cerámica", cambio="cancelado", starts_on=_VIAJE + timedelta(days=9)),
    )
    assert _events(c1)[0]["ps"] is None


def test_la_copia_que_memex_escribio_en_google_se_cancela_con_el_compromiso() -> None:
    # 2026-10-19: la cita del 26 se canceló por correo; se canceló la fila extraída pero la copia
    # que memex había subido a Google (reimportada como fila del proveedor en el MISMO
    # consolidado) la mantenía viva en la agenda y en Google.
    src = _source()
    confirm = _mail(src, subject="Su cita está confirmada", body="Cita 731991-555 …", at=_T0)
    _persist(confirm, _item(confirm, "Cita de Medicina Interna", commitment="confirmado"))
    run_consolidation(1)
    [extraida] = [e["id"] for e in _events(confirm)]
    with connection() as c:
        aid = int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_provider_accounts (user_id, provider, account_label, "
                    "calendar_id, token_path_env, write_back, push_commitments) VALUES (1, "
                    "'google', 'me@gmail.com', 'primary', 'X', true, "
                    "CAST(ARRAY['confirmado'] AS TEXT[])) RETURNING id"
                )
            ).scalar_one()
        )
        cons = int(
            c.execute(
                text("SELECT consolidated_id FROM mod_calendar_event_links WHERE event_id = :e"),
                {"e": extraida},
            ).scalar_one()
        )
        peid, ajena_peid = f"g-{uuid4().hex[:8]}", f"g-{uuid4().hex[:8]}"
        c.execute(
            text(
                "INSERT INTO mod_calendar_writeback (user_id, consolidated_id, "
                "provider_account_id, provider_event_id, state) VALUES (1, :c, :a, :p, 'synced')"
            ),
            {"c": cons, "a": aid, "p": peid},
        )
        copias = []
        for p in (peid, ajena_peid):  # la escrita por memex y una que el dueño creó en Google
            eid = int(
                c.execute(
                    text(
                        "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, "
                        "starts_on, origin, provider, provider_account_id, provider_event_id, "
                        "provider_status) VALUES (1, '{}', 'Cita de Medicina Interna', :d, "
                        "'provider', 'google', :a, :p, 'confirmed') RETURNING id"
                    ),
                    {"d": _VIAJE, "a": aid, "p": p},
                ).scalar_one()
            )
            c.execute(
                text(
                    "INSERT INTO mod_calendar_event_links (user_id, consolidated_id, event_id) "
                    "VALUES (1, :c, :e)"
                ),
                {"c": cons, "e": eid},
            )
            copias.append(eid)

    cancel = _mail(
        src,
        subject="Su cita se encuentra cancelada",
        body="Cita 731991-555 cancelada por reasignación.",
        at=_T0 + timedelta(minutes=10),
    )
    _persist(
        cancel, _item(cancel, "Cita cancelada", cambio="cancelado", referencias=["731991-555"])
    )

    with connection() as c:
        estado = {
            int(r[0]): (r[1], r[2])
            for r in c.execute(
                text(
                    "SELECT id, provider_status, metadata->>'cancelled_method' "
                    "FROM mod_calendar_events WHERE id = ANY(:ids)"
                ),
                {"ids": [extraida, *copias]},
            ).all()
        }
    assert estado[extraida] == ("cancelled", "referencia")
    assert estado[copias[0]] == ("cancelled", "copia_en_proveedor")
    assert estado[copias[1]] == ("confirmed", None), "un evento propio del dueño no se toca"


def test_la_factura_de_un_cambio_de_asiento_no_cancela_el_billete_de_la_misma_rafaga() -> None:
    """Veloz (2026-10-16): el cambio de asiento llegó junto con una «factura» de -21,49 € por el
    billete viejo; el extractor la leyó como cancelación y tachó el bus vigente. Lo de la misma
    ráfaga (mismo minuto) es una sola operación."""
    src = _source()
    at = _T0 + timedelta(days=3)
    asiento = _mail(
        src,
        subject="Tu asiento ha cambiado (Nº de reserva 5550102030)",
        body="Lisboa - Sevilla 22:25",
        at=at,
    )
    _persist(asiento, _item(asiento, "Bus Lisboa - Sevilla", referencias=["5550102030"]))
    factura = _mail(
        src,
        subject="Correo electrónico del justificante de pago",
        body="Gracias por tu reserva (#5550102030). Cupón a crédito: -21,49 €",
        at=at + timedelta(seconds=20),
    )
    _persist(
        factura,
        _item(factura, "Bus Lisboa - Sevilla", cambio="cancelado", referencias=["5550102030"]),
    )
    assert [r["ps"] for r in _events(asiento)] == [None]


def test_los_avisos_de_cobro_de_una_reserva_cancelada_quedan_atados_a_la_cancelacion() -> None:
    """Viajalia (2026-10-08): «hubo un problema con el pago» de la reserva 100200300400 no dejó
    evento propio; cuando la reserva se canceló, sus cobros y su tarea seguían «por resolver»."""
    from memex.modules.calendar.cambios import mensajes_de_reservas_canceladas

    src = _source()
    at = datetime.now(UTC) - timedelta(days=2)
    reserva = _mail(src, subject="Tu reserva", body="Reserva 100200300400 Bogotá - Lisboa", at=at)
    _persist(reserva, _item(reserva, "Vuelo Bogotá - Lima", referencias=["100200300400"]))
    cobro = _mail(
        src,
        subject="Problema con el pago (nro. 100200300400)",
        body="Pago fallido",
        at=at + timedelta(minutes=5),
    )
    otra = _mail(src, subject="Tu reserva", body="Reserva 100200309999 Madrid", at=at)
    _persist(otra, _item(otra, "Vuelo Madrid", referencias=["100200309999"]))
    cancela = _mail(
        src,
        subject="Compra cancelada",
        body="Reserva 100200300400 cancelada",
        at=at + timedelta(hours=1),
    )
    _persist(
        cancela, _item(cancela, "Vuelo cancelado", cambio="cancelado", referencias=["100200300400"])
    )

    with connection() as c:
        ids = mensajes_de_reservas_canceladas(c, 1)
    assert {reserva, cobro, cancela} <= ids
    assert otra not in ids


def test_la_reserva_y_su_cancelacion_en_el_mismo_lote() -> None:
    """Un reproceso trae la reserva y su cancelación juntas: la cancelación no encontraba nada
    porque la reserva todavía no estaba guardada (los vuelos volvían a la agenda)."""
    src = _source()
    reserva = _mail(src, subject="Tu viaje está confirmado", body="Reserva 100200301234", at=_T0)
    cancela = _mail(
        src,
        subject="Compra cancelada",
        body="Reserva 100200301234 cancelada",
        at=_T0 + timedelta(minutes=10),
    )

    async def run() -> int:
        with connection() as conn:
            ctx = ModuleContext(
                user_id=1,
                conn=conn,
                llm=cast(LLMClient, None),
                deps={},
                summary_id=None,
                inbox_ids=(reserva, cancela),
            )
            return await CalendarModule().persist(
                ctx,
                [
                    _item(reserva, "Vuelo a Lisboa", referencias=["100200301234"]),
                    _item(
                        cancela, "Vuelo cancelado", cambio="cancelado", referencias=["100200301234"]
                    ),
                ],
            )

    asyncio.run(run())
    assert [r["ps"] for r in _events(reserva)] == ["cancelled"]


def test_la_cancelacion_con_fecha_alcanza_el_evento_que_google_creo_desde_gmail() -> None:
    """2026-11-07: Trenia avisó «tu tren está suprimido» y el tren que Google había creado desde el
    correo de la reserva (sin mensaje de origen en memex) siguió confirmado. Se cancela el que
    estaba antes del aviso con esa fecha y título parecido; no la copia que memex escribió (esa va
    por `cancel_own_provider_copies`) ni lo que el proveedor tocó DESPUÉS del aviso."""
    src = _source()
    dia = _VIAJE + timedelta(days=12)
    with connection() as c:

        def google(title: str, updated: datetime, metadata: str = "{}", d: date = dia) -> int:
            return int(
                c.execute(
                    text(
                        "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, "
                        "starts_on, start_time, origin, provider, provider_event_id, "
                        "provider_status, provider_updated, metadata) VALUES (1, '{}', :t, :d, "
                        "'11:53', 'provider', 'google', :p, 'confirmed', :u, CAST(:m AS JSONB)) "
                        "RETURNING id"
                    ),
                    {
                        "t": title,
                        "d": d,
                        "p": f"g-{uuid4().hex[:8]}",
                        "u": updated,
                        "m": metadata,
                    },
                ).scalar_one()
            )

        tren = "Train to CÓRDOBA CENTRAL"
        de_gmail = google(tren, _T0)
        copia_memex = google(tren, _T0, '{"memex_consolidated_id": "9"}')
        tocado_despues = google(tren, _T0 + timedelta(days=3))
        otro_dia = google(tren, _T0, d=dia + timedelta(days=1))
    aviso = _mail(
        src,
        subject="Importante: cambios en tu viaje",
        body="Accidente ferroviario: tu tren está suprimido.",
        at=_T0 + timedelta(days=1),
        sender="trenia@clientes.trenia.test",
    )
    _persist(
        aviso,
        _item(aviso, "Tren Trenia a Córdoba Central", cambio="cancelado", starts_on=dia),
    )
    with connection() as c:
        estado = {
            int(r[0]): (r[1], r[2])
            for r in c.execute(
                text(
                    "SELECT id, provider_status, metadata->>'cancelled_method' "
                    "FROM mod_calendar_events WHERE id = ANY(:ids)"
                ),
                {"ids": [de_gmail, copia_memex, tocado_despues, otro_dia]},
            ).all()
        }
    assert estado[de_gmail] == ("cancelled", "fecha_titulo")
    assert estado[copia_memex] == ("confirmed", None), "la copia de memex sigue al compromiso"
    assert estado[tocado_despues] == ("confirmed", None), "lo que Google tocó después del aviso"
    assert estado[otro_dia] == ("confirmed", None)


def test_el_mismo_remitente_relaja_el_parecido_de_titulos_con_fecha() -> None:
    """«Tren Trenia a Córdoba Central» se parece 0,32 a «Tren AVE Sevilla-Córdoba»: por debajo
    del piso general, pero si el aviso viene del mismo dominio que la reserva (hasta un subdominio),
    alcanza. De otro remitente, no."""
    src = _source()
    dia = _VIAJE + timedelta(days=13)
    compra = _mail(
        src,
        subject="Tu compra",
        body="Billete Sevilla - Córdoba",
        at=_T0,
        sender="compras@trenia.test",
    )
    _persist(compra, _item(compra, "Tren AVE Sevilla-Córdoba", starts_on=dia))
    ajeno = _mail(
        src,
        subject="Cambios en tu viaje",
        body="tu tren está suprimido",
        at=_T0 + timedelta(days=1),
        sender="avisos@agencia.test",
    )
    _persist(
        ajeno, _item(ajeno, "Tren Trenia a Córdoba Central", cambio="cancelado", starts_on=dia)
    )
    assert _events(compra)[0]["ps"] is None, "otro remitente con poco parecido no cancela"
    propio = _mail(
        src,
        subject="Cambios en tu viaje",
        body="tu tren está suprimido",
        at=_T0 + timedelta(days=2),
        sender="trenia@clientes.trenia.test",
    )
    _persist(
        propio,
        _item(propio, "Tren Trenia a Córdoba Central", cambio="cancelado", starts_on=dia),
    )
    assert _events(compra)[0]["ps"] == "cancelled"
    assert _events(compra)[0]["metadata"]["cancelled_method"] == "fecha_titulo"


def test_la_cancelacion_sin_fecha_del_mismo_remitente_retira_la_serie() -> None:
    """2026-11-07: el instituto de inglés retiró la prematrícula del curso C1-3 de las 15:10 sin
    repetir la fecha; la clase siguió viva dos semanas (9 recordatorios). Un `cancelado` sin fecha
    cancela la serie (o el evento futuro) del mismo dominio con título parecido y la misma hora; no
    lo de otro remitente ni lo ya pasado."""
    from datetime import time as _time

    src = _source()
    info = _mail(
        src,
        subject="Un nuevo ciclo está por comenzar",
        body="Programa Intensivo - Nivel C1-3, lunes a viernes 3:10 p.m.",
        at=_T0,
        sender="comunicaciones@idiomas.test",
    )
    _persist(
        info,
        _item(
            info,
            "Programa Intensivo - Nivel C1-3 (Centro de Idiomas Americano)",
            starts_on=_VIAJE,
            start_time=_time(15, 10),
            recurrence={"freq": "weekly", "byday": ["MO", "TU", "WE", "TH", "FR"]},
            commitment="confirmado",
        ),
    )
    pasado = _mail(
        src,
        subject="Clase de prueba",
        body="Clase de prueba del nivel C1-3",
        at=_T0 - timedelta(days=20),
        sender="comunicaciones@idiomas.test",
    )
    _persist(
        pasado,
        _item(
            pasado,
            "Clase de prueba Nivel C1-3 (Centro de Idiomas Americano)",
            starts_on=_T0.date() - timedelta(days=10),
            start_time=_time(15, 10),
        ),
    )
    # el ciclo anterior del mismo curso (serie ya terminada) y el curso vecino que sigue en
    # paralelo (C1-2, misma hora: 0,33 de parecido por trigramas) no se tocan
    terminado = _mail(
        src,
        subject="Ciclo anterior",
        body="Programa Intensivo - Nivel C1-3, ciclo de septiembre",
        at=_T0 - timedelta(days=60),
        sender="comunicaciones@idiomas.test",
    )
    _persist(
        terminado,
        _item(
            terminado,
            "Programa Intensivo - Nivel C1-3 (Centro de Idiomas Americano)",
            starts_on=_T0.date() - timedelta(days=45),
            start_time=_time(15, 10),
            recurrence={
                "freq": "weekly",
                "byday": ["MO", "TU", "WE", "TH", "FR"],
                "until": _T0.date() - timedelta(days=12),  # terminó antes del aviso
            },
        ),
    )
    vecino = _mail(
        src,
        subject="Nivel C1-2",
        body="Programa Intensivo - Nivel C1-2, lunes a viernes 3:10 p.m.",
        at=_T0,
        sender="comunicaciones@idiomas.test",
    )
    _persist(
        vecino,
        _item(
            vecino,
            "Programa Intensivo - Nivel C1-2 (Centro de Idiomas Americano)",
            starts_on=_VIAJE,
            start_time=_time(15, 10),
            recurrence={"freq": "weekly", "byday": ["MO", "TU", "WE", "TH", "FR"]},
        ),
    )
    cancelacion = "Curso Nivel C1-3 - Sede Centro (Programa Ciclo Noviembre)"
    ajeno = _mail(
        src,
        subject="Cancelación",
        body="El curso Nivel C1-3 fue retirado",
        at=_T0 + timedelta(days=1),
        sender="noreply@otraescuela.test",
    )
    _persist(
        ajeno,
        _item(ajeno, cancelacion, cambio="cancelado", starts_on=None, start_time=_time(15, 10)),
    )
    assert _events(info)[0]["ps"] is None, "otro remitente no cancela la serie"
    aviso = _mail(
        src,
        subject="Cancelación Curso Nivel C1-3",
        body="tu orden de prematrícula para el nivel C1-3 fue retirada",
        at=_T0 + timedelta(days=2),
        sender="noreply@idiomas.test",
    )
    _persist(
        aviso,
        _item(aviso, cancelacion, cambio="cancelado", starts_on=None, start_time=_time(15, 10)),
    )
    assert _events(info)[0]["ps"] == "cancelled"
    assert _events(info)[0]["metadata"]["cancelled_method"] == "remitente_titulo"
    assert _events(pasado)[0]["ps"] is None, "lo ya pasado no se toca"
    assert _events(terminado)[0]["ps"] is None, "la serie que ya terminó no se toca"
    assert _events(vecino)[0]["ps"] is None, "C1-2 no es C1-3: los números mandan"


def test_el_grupo_cae_con_el_miembro_cancelado() -> None:
    """2026-11-07: el aviso de Trenia alcanzó por fecha+título al tren que Google creó («Train to
    MADRID-PUERTA DEL NORTE…») pero no a su gemelo extraído («Tren AVE Córdoba-Madrid», 0,21), y
    el grupo siguió vivo. Si un miembro cae `cancelado`, los gemelos anteriores al aviso caen con
    él; no el que llegó después ni los de un grupo cuyo cancelado fue un `reprogramado`."""
    from memex.modules.calendar.cambios import cancel_group_siblings

    src = _source()
    dia = _VIAJE + timedelta(days=14)
    compra = _mail(
        src, subject="Billete", body="Córdoba - Madrid", at=_T0, sender="venta@trenia.test"
    )
    _persist(compra, _item(compra, "Tren AVE Córdoba-Madrid", starts_on=dia))
    [gemelo] = [e["id"] for e in _events(compra)]
    tarde = _mail(src, subject="Billete", body="Córdoba - Madrid", at=_T0 + timedelta(days=5))
    _persist(tarde, _item(tarde, "Tren AVE Córdoba-Madrid (reemisión)", starts_on=dia))
    [posterior] = [e["id"] for e in _events(tarde)]
    with connection() as c:
        google = int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_events (user_id, source_inbox_ids, title, starts_on, "
                    "origin, provider, provider_event_id, provider_status, provider_updated) "
                    "VALUES (1, '{}', 'Train to MADRID-PUERTA DEL NORTE-ELENA FUENTES', :d, "
                    "'provider', 'google', :p, 'confirmed', :u) RETURNING id"
                ),
                {"d": dia, "p": f"g-{uuid4().hex[:8]}", "u": _T0},
            ).scalar_one()
        )
        cons = int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_consolidated (user_id, title, starts_on) "
                    "VALUES (1, 'Tren Córdoba-Madrid', :d) RETURNING id"
                ),
                {"d": dia},
            ).scalar_one()
        )
        for eid in (gemelo, posterior, google):
            c.execute(
                text(
                    "INSERT INTO mod_calendar_event_links (user_id, consolidated_id, event_id) "
                    "VALUES (1, :c, :e)"
                ),
                {"c": cons, "e": eid},
            )
    aviso = _mail(
        src,
        subject="Cambios en tu viaje",
        body="tu tren está suprimido",
        at=_T0 + timedelta(days=1),
        sender="avisos@agencia.test",  # otro remitente: el gemelo extraído no entra por título
    )
    _persist(
        aviso,
        _item(
            aviso,
            "Tren Trenia a Madrid-Puerta del Norte-Elena Fuentes",
            cambio="cancelado",
            starts_on=dia,
        ),
    )
    with connection() as c:
        estado = {
            int(r[0]): (r[1], r[2])
            for r in c.execute(
                text(
                    "SELECT id, provider_status, metadata->>'cancelled_method' "
                    "FROM mod_calendar_events WHERE id = ANY(:ids)"
                ),
                {"ids": [google, gemelo, posterior]},
            ).all()
        }
    assert estado[google] == ("cancelled", "fecha_titulo")
    assert estado[gemelo] == ("cancelled", "grupo")
    assert estado[posterior] == (None, None), "lo que llegó después del aviso no cae"

    # un grupo cuyo cancelado fue un `reprogramado` no arrastra a la versión nueva
    vieja = _mail(src, subject="Cita", body="Cita a las 9", at=_T0)
    _persist(vieja, _item(vieja, "Cita de control", starts_on=dia + timedelta(days=1)))
    [cita_vieja] = [e["id"] for e in _events(vieja)]
    nueva = _mail(src, subject="Cita", body="Cita a las 11", at=_T0 + timedelta(hours=2))
    _persist(nueva, _item(nueva, "Cita de control", starts_on=dia + timedelta(days=1)))
    [cita_nueva] = [e["id"] for e in _events(nueva)]
    with connection() as c:
        c.execute(
            text(
                "UPDATE mod_calendar_events SET provider_status = 'cancelled', metadata = metadata "
                "|| jsonb_build_object('cancelled_kind', 'reprogramado', 'cancelled_by_inbox_id', "
                "CAST(:by AS bigint)) WHERE id = :id"
            ),
            {"by": nueva, "id": cita_vieja},
        )
        cons2 = int(
            c.execute(
                text(
                    "INSERT INTO mod_calendar_consolidated (user_id, title, starts_on) "
                    "VALUES (1, 'Cita de control', :d) RETURNING id"
                ),
                {"d": dia + timedelta(days=1)},
            ).scalar_one()
        )
        for eid in (cita_vieja, cita_nueva):
            c.execute(
                text(
                    "INSERT INTO mod_calendar_event_links (user_id, consolidated_id, event_id) "
                    "VALUES (1, :c, :e)"
                ),
                {"c": cons2, "e": eid},
            )
        caidos = cancel_group_siblings(c, 1)  # el barrido de la consolidación
    assert cita_nueva not in caidos
    assert _events(nueva)[0]["ps"] is None


def test_los_numeros_del_titulo_tienen_que_coincidir() -> None:
    from memex.modules.calendar.cambios import _numbers_agree

    assert _numbers_agree("Vuelo ZZ4821 Madrid-Lisboa", "Vuelo ZZ 4821 del 23/10 cancelado")
    assert _numbers_agree("Tren AVE Sevilla-Córdoba", "Tren Trenia a Córdoba del 31/10")
    assert _numbers_agree("Cita de control", "Cita 731991-555 cancelada")
    assert not _numbers_agree("Programa Intensivo - Nivel C1-2", "Curso Nivel C1-3 - Sede Centro")
    assert not _numbers_agree("Taller en Sala 3", "Taller en Sala 4 cancelado")
