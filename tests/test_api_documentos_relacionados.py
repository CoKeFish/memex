"""Los documentos de algo (un vuelo): los mensajes con los códigos de reserva/tiquete que se leen
del texto, sus adjuntos (un PDF se ve página a página como imagen) y el mensaje entero para
leerlo en la app."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pymupdf
import pytest
from sqlalchemy import text

from memex.api.object_store import set_object_store
from memex.db import connection
from memex.documentos.relacionados import codigos

from .test_api_media import FakeStore, _media_item, _record


@pytest.fixture
def almacen() -> Iterator[FakeStore]:
    store = FakeStore()
    set_object_store(store)
    yield store
    set_object_store(None)


_CORREO = (
    "Your reservation is confirmed and tickets have been issued. FareHub Reservation Code: "
    "HZKTWQ Airline Confirmation Code(s): 7HZKTW Traveler(s): R T Ticket Number(s): Document "
    "9990001112223 Itinerary: Fri 23 Oct - Aerosur 73"
)


def test_codigos_de_reserva_y_tiquete() -> None:
    assert codigos(_CORREO) == [
        {"tipo": "reserva", "valor": "HZKTWQ"},
        {"tipo": "reserva", "valor": "7HZKTW"},
        {"tipo": "tiquete", "valor": "9990001112223"},
    ]
    assert codigos("* Código de reserva: **HZKTWQ*") == [{"tipo": "reserva", "valor": "HZKTWQ"}]
    assert codigos("RESERVA PENDIENTE DE PAGO 100200300400") == [
        {"tipo": "reserva", "valor": "100200300400"}
    ]
    # Una palabra en mayúsculas o un año no son un código.
    assert codigos("Your booking status CONFIRMED; reserva para el 2026") == []


def _pdf(paginas: int) -> bytes:
    doc = pymupdf.open()
    for i in range(paginas):
        doc.new_page().insert_text((72, 72), f"Pase de abordar {i + 1}")
    out = bytes(doc.tobytes())
    doc.close()
    return out


def test_relacionados_lectura_y_pagina(
    client: Any, seed_source: dict[str, Any], almacen: FakeStore
) -> None:
    sid = seed_source["id"]
    pdf = _media_item(_pdf(2), content_type="application/pdf", filename="tiquete.pdf")
    con_pdf = _record(sid, "d1", [pdf])
    con_pdf["payload"] = {"subject": "Tu tiquete", "body_text": "Adjuntamos tu tiquete."}
    correo = _record(sid, "d2", [])
    correo["payload"] = {"subject": "Reserva confirmada", "body_text": _CORREO}
    ruido = _record(sid, "d3", [])
    ruido["payload"] = {"subject": "Promo", "body_text": "Viaja con estilo"}
    client.post("/ingest/batch", json={"records": [con_pdf, correo, ruido]})
    with connection() as c:
        ids = {
            r[0]: r[1]
            for r in c.execute(
                text("SELECT external_id, id FROM inbox WHERE external_id LIKE 'd%'")
            )
        }
    docs = client.get(
        "/documentos/relacionados", params={"ids": ",".join(str(i) for i in ids.values())}
    ).json()
    assert [d["asunto"] for d in docs][-1] == "Promo"  # lo que no es documento va al final
    por_asunto = {d["asunto"]: d for d in docs}
    assert [c["valor"] for c in por_asunto["Reserva confirmada"]["codigos"]] == [
        "HZKTWQ",
        "7HZKTW",
        "9990001112223",
    ]
    [adj] = por_asunto["Tu tiquete"]["adjuntos"]
    assert adj["filename"] == "tiquete.pdf" and adj["paginas"] == 2

    r = client.get(f"/media/{adj['id']}/pagina/2")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert client.get(f"/media/{adj['id']}/pagina/3").status_code == 404

    lec = client.get(f"/documentos/lectura/{ids['d2']}").json()
    assert lec["asunto"] == "Reserva confirmada" and "Aerosur 73" in lec["texto"]
    assert client.get("/documentos/lectura/999999").status_code == 404


def test_relacionados_trae_los_enlaces_que_sirven(
    client: Any, seed_source: dict[str, Any], almacen: FakeStore
) -> None:
    sid = seed_source["id"]
    aviso = _record(sid, "e1", [])
    aviso["payload"] = {
        "subject": "Charla abierta",
        "body_text": (
            "Te esperamos.\nEnlace para unirse: https://meet.google.com/abc-defg-hij\n"
            "Darse de baja: https://boletin.ejemplo.org/baja?u=1\n"
        ),
    }
    relleno = "relleno " * 120
    boletin = _record(sid, "e2", [])
    boletin["payload"] = {
        "subject": "Boletín",
        "body_text": "".join(
            f"Taller número {i} de cerámica\nMás información <https://ejemplo.org/t/{i}>\n"
            f"{relleno}\n"
            for i in range(9)
        )
        + "Charla abierta\nReserva tu lugar: https://luma.com/charla-demo\n",
    }
    client.post("/ingest/batch", json={"records": [aviso, boletin]})
    with connection() as c:
        ids = [r[0] for r in c.execute(text("SELECT id FROM inbox WHERE external_id LIKE 'e%'"))]
    params = {"ids": ",".join(str(i) for i in ids)}

    def enlaces(**extra: str) -> dict[str, list[tuple[str, str]]]:
        docs = client.get("/documentos/relacionados", params={**params, **extra}).json()
        return {d["asunto"]: [(e["tipo"], e["url"]) for e in d["enlaces"]] for d in docs}

    # Sin saber de qué se busca, del boletín no se ofrece ninguno; del aviso, su sala.
    assert enlaces() == {
        "Charla abierta": [("reunion", "https://meet.google.com/abc-defg-hij")],
        "Boletín": [],
    }
    assert enlaces(titulo="Charla abierta")["Boletín"] == [
        ("pagina", "https://luma.com/charla-demo")
    ]


def test_codigos_partidos_en_lineas() -> None:
    t = "Ticket Number(s):\n  Document\n  9990001112223\nFareHub Reservation Code:\nHZKTWQ"
    assert {c["valor"] for c in codigos(t)} == {"9990001112223", "HZKTWQ"}
