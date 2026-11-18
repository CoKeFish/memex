"""/radar: anuncios próximos del calendario + ofertas de quien ya te escribe cosas relevantes;
«me interesa» (→ provisional) y «descartar» (esconde sin borrar)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import text

from memex.db import connection
from memex.modules.calendar.manual import add_event, set_commitment_level, show_event


def _msg(
    source_id: int,
    ext: str,
    *,
    sender: str,
    name: str = "",
    subject: str,
    verdict: str,
    tipo: str,
    days_ago: int = 1,
) -> int:
    payload = {
        "from": {"email": sender, "name": name},
        "subject": subject,
        "body_text": f"cuerpo   de {subject}",
    }
    with connection() as c:
        iid = int(
            c.execute(
                text(
                    "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                    "VALUES (1, :sid, :eid, :occ, CAST(:p AS JSONB)) RETURNING id"
                ),
                {
                    "sid": source_id,
                    "eid": ext,
                    "occ": datetime.now(UTC) - timedelta(days=days_ago),
                    "p": json.dumps(payload),
                },
            ).scalar_one()
        )
        c.execute(
            text(
                "INSERT INTO relevance_verdicts (user_id, inbox_id, verdict, method, tipo) "
                "VALUES (1, :iid, :v, 'llm', :t)"
            ),
            {"iid": iid, "v": verdict, "t": tipo},
        )
    return iid


def _evento(title: str, day: date) -> int:
    return int(add_event(1, title=title, starts_on=day)["consolidated_ids"][0])


def _anuncio(title: str, day: date) -> int:
    cons_id = _evento(title, day)
    set_commitment_level(1, cons_id, "anuncio")
    return cons_id


def test_radar_anuncios_interesa_y_descartar(client: Any) -> None:
    hoy = date.today()
    feria = _anuncio("Feria de innovación", hoy + timedelta(days=3))
    lejos = _anuncio("Congreso en 6 meses", hoy + timedelta(days=180))
    pasado = _anuncio("Charla de ayer", hoy - timedelta(days=1))
    confirmado = _evento("Mi clase", hoy + timedelta(days=2))

    body = client.get("/radar").json()
    ids = [a["id"] for a in body["anuncios"]]
    assert feria in ids and lejos not in ids and pasado not in ids and confirmado not in ids
    assert body["dias"] == 45 and body["ofertas"] == []
    assert lejos in [a["id"] for a in client.get("/radar?dias=365").json()["anuncios"]]

    # «me interesa»: pasa a provisional (tu palabra) y sale del radar
    r = client.post(f"/radar/anuncios/{feria}/interesa")
    assert r.status_code == 200 and r.json()["commitment"] == "provisional"
    assert show_event(1, feria)["commitment"] == "provisional"
    assert feria not in [a["id"] for a in client.get("/radar").json()["anuncios"]]
    assert client.post("/radar/anuncios/999999/interesa").status_code == 404

    # «descartar»: se esconde del radar, pero el calendario lo conserva como anuncio
    otro = _anuncio("Taller de cocina", hoy + timedelta(days=5))
    assert client.post(f"/radar/anuncio/{otro}/descartar").status_code == 204
    assert otro not in [a["id"] for a in client.get("/radar").json()["anuncios"]]
    assert show_event(1, otro)["commitment"] == "anuncio"
    assert client.delete(f"/radar/anuncio/{otro}/descartar").status_code == 204
    assert otro in [a["id"] for a in client.get("/radar").json()["anuncios"]]
    assert client.post(f"/radar/cosa/{otro}/descartar").status_code == 422


def test_radar_ofertas_solo_de_quien_ya_tratas(client: Any, seed_source: dict[str, Any]) -> None:
    sid = int(seed_source["id"])
    # el instituto ya te mandó algo relevante → su descuento entra
    _msg(
        sid,
        "r1",
        sender="admisiones@instituto.edu",
        subject="Tu matrícula",
        verdict="relevant",
        tipo="otro",
    )
    promo = _msg(
        sid,
        "o1",
        sender="mercadeo@instituto.edu",
        name="Instituto",
        subject="15% de descuento en el próximo ciclo",
        verdict="not_relevant",
        tipo="oferta",
    )
    # la tienda de juegos: el gate ya la marcó relevante (wishlist) → entra
    wish = _msg(
        sid,
        "o2",
        sender="noreply@tienda.com",
        subject="Juego en oferta",
        verdict="relevant",
        tipo="oferta",
    )
    # publicidad de un desconocido → fuera
    _msg(
        sid,
        "o3",
        sender="promo@zapatos.com",
        subject="Nuevas botas",
        verdict="not_relevant",
        tipo="oferta",
    )
    # oferta vieja → fuera del horizonte
    _msg(
        sid,
        "o4",
        sender="mercadeo@instituto.edu",
        subject="Descuento de hace dos meses",
        verdict="not_relevant",
        tipo="oferta",
        days_ago=60,
    )
    # relevante pero no es oferta → no es del radar
    _msg(
        sid,
        "r2",
        sender="mercadeo@instituto.edu",
        subject="Horario",
        verdict="relevant",
        tipo="otro",
    )

    body = client.get("/radar").json()
    by_id = {o["inbox_id"]: o for o in body["ofertas"]}
    assert set(by_id) == {promo, wish}
    assert by_id[promo]["sender"] == "Instituto" and not by_id[promo]["relevant"]
    assert by_id[promo]["motivo"] == "instituto.edu ya te manda cosas relevantes"
    assert by_id[wish]["relevant"] and by_id[wish]["motivo"] == "el gate lo marcó relevante para ti"
    assert by_id[promo]["snippet"] == "cuerpo de 15% de descuento en el próximo ciclo"
    assert client.post(f"/radar/oferta/{promo}/descartar").status_code == 204
    assert set(o["inbox_id"] for o in client.get("/radar").json()["ofertas"]) == {wish}
