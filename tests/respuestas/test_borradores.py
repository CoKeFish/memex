"""Borradores: la respuesta para Gmail (con el hilo) y la cola de Outlook por el gateway."""

from __future__ import annotations

import email
import email.policy
import json
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any

from sqlalchemy import text

from memex.db import connection
from memex.respuestas.borradores import asunto_de_respuesta, mime_respuesta

RECIBIDO = datetime(2026, 10, 19, 17, 9, tzinfo=UTC)
ORIGINAL: dict[str, Any] = {
    "from": {"email": "lisbon@hostel.com", "name": "Casa Marina"},
    "reply_to": [],
    "subject": "Registration card",
    "message_id": "ficha@hostel.com",
    "references": ["<a@hostel.com>"],
    "body_text": "Please fill the registration card and send it back before arrival.\n\n"
    "El lun, 1 ene 2026 a las 9:00, Reservas escribió:\n> viejo",
}


def test_el_borrador_va_en_el_hilo_y_cita_el_original() -> None:
    raw = mime_respuesta(
        ORIGINAL,
        de="yo@gmail.com",
        asunto="",
        cuerpo="Hola,\n\nAdjunto la ficha.\n\nMateo",
        recibido=RECIBIDO,
    )
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    assert msg["To"] == "Casa Marina <lisbon@hostel.com>"
    assert msg["Subject"] == "Re: Registration card"
    assert msg["In-Reply-To"] == "<ficha@hostel.com>"
    assert msg["References"] == "<a@hostel.com> <ficha@hostel.com>"
    assert isinstance(msg, EmailMessage)
    assert msg.get_content_type() == "text/plain"
    cuerpo = msg.get_content()
    assert cuerpo.startswith("Hola,\n\nAdjunto la ficha.")
    assert "> Please fill the registration card" in cuerpo
    assert "viejo" not in cuerpo  # la cita de la cita no se repite
    assert "omitidos" not in cuerpo


def test_reply_to_manda_y_el_asunto_no_se_duplica() -> None:
    p = {**ORIGINAL, "reply_to": [{"email": "reservas@hostel.com"}], "subject": "RE: Card"}
    raw = mime_respuesta(p, de="yo@gmail.com", asunto="", cuerpo="ok", recibido=RECIBIDO)
    msg = email.message_from_bytes(raw)
    assert msg["To"] == "reservas@hostel.com"
    assert asunto_de_respuesta(p) == "RE: Card"


def _pendiente_outlook(sid: int) -> int:
    with connection() as c:
        iid = int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    "VALUES (1, :s, 'outlook:ENTRY1', :t, CAST(:p AS JSONB)) RETURNING id"
                ),
                {
                    "s": sid,
                    "t": datetime.now(UTC) - timedelta(hours=2),
                    "p": json.dumps({**ORIGINAL, "message_id": "<u@universidad.edu.co>"}),
                },
            ).scalar_one()
        )
        return int(
            c.execute(
                text(
                    "INSERT INTO mod_respuestas (user_id, inbox_id, canal, via, pide, borrador) "
                    "VALUES (1, :i, 'correo', 'directo', 'la ficha', 'Hola, va la ficha.') "
                    "RETURNING id"
                ),
                {"i": iid},
            ).scalar_one()
        )


def test_la_cola_de_outlook_por_el_gateway(client: Any) -> None:
    sid = client.post(
        "/gateway/plugins/outlook-desktop/state", json={"source_type": "outlook"}
    ).json()["source_id"]
    rid = _pendiente_outlook(sid)

    r = client.get("/gateway/plugins/outlook-desktop/borradores")
    assert r.status_code == 200
    (b,) = r.json()
    assert (b["id"], b["external_id"]) == (rid, "outlook:ENTRY1")
    assert b["asunto"] == "Re: Registration card"
    assert b["cuerpo"] == "Hola, va la ficha."

    # Un fallo no se anota: vuelve a pedirse.
    client.post(f"/gateway/plugins/outlook-desktop/borradores/{rid}", json={"ok": False})
    assert len(client.get("/gateway/plugins/outlook-desktop/borradores").json()) == 1
    r = client.post(
        f"/gateway/plugins/outlook-desktop/borradores/{rid}", json={"ok": True, "ref": "DRAFT9"}
    )
    assert r.json() == {"anotado": True}
    assert client.get("/gateway/plugins/outlook-desktop/borradores").json() == []
    with connection() as c:
        en = c.execute(
            text("SELECT borrador_en FROM mod_respuestas WHERE id = :i"), {"i": rid}
        ).scalar_one()
    assert en["outlook"]["ref"] == "DRAFT9"


def test_la_app_lista_y_marca(client: Any) -> None:
    sid = client.post(
        "/gateway/plugins/outlook-desktop/state", json={"source_type": "outlook"}
    ).json()["source_id"]
    rid = _pendiente_outlook(sid)
    items = client.get("/respuestas").json()["items"]
    assert [i["id"] for i in items] == [rid]
    assert items[0]["de"] == "Casa Marina"
    r = client.post(f"/respuestas/{rid}/estado", json={"status": "respondida"})
    assert r.status_code == 200
    assert client.get("/respuestas").json()["items"] == []
    assert client.post("/respuestas/999/estado", json={"status": "respondida"}).status_code == 404
    assert client.post(f"/respuestas/{rid}/estado", json={"status": "otra"}).status_code == 422
