"""Subasuntos: un asunto con un padre (un solo padre, sin ciclos), el agrupador que arma la
jerarquía sobre el catálogo (codex falso) y lo que se ve en la API.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from memex.db import connection
from memex.modules.asuntos import notas, store, subasuntos
from tests.asuntos._seed import asunto


def _ask(payload: dict[str, Any], prompts: list[str] | None = None) -> Any:
    async def ask(prompt: str) -> str:
        if prompts is not None:
            prompts.append(prompt)
        return json.dumps(payload, ensure_ascii=False)

    return ask


def _grupo(padre: str, hijos: list[int], **kw: Any) -> dict[str, Any]:
    return {
        "padre": padre,
        "nuevo_nombre": kw.get("nombre", ""),
        "nuevo_tipo": kw.get("tipo", "viaje"),
        "nuevo_descripcion": kw.get("desc", ""),
        "hijos": [f"A{h}" for h in hijos],
        "relacion": kw.get("relacion", "parte_de"),
        "confianza": kw.get("conf", 0.9),
        "razon": "prueba",
    }


def test_un_solo_padre_mover_y_sin_ciclos(conn: Any) -> None:
    beca = asunto("Beca de viaje al congreso")
    hotel = asunto("Estadía en el hostal del centro")
    otro = asunto("Congreso de robótica")
    with connection() as c:
        assert store.set_parent(c, 1, hotel, beca)
        assert store.parent_of(c, 1, hotel) == (beca, "parte_de", "manual")
        # una relación «parte_de» suelta no le da un segundo padre
        assert not store.add_relation(c, 1, hotel, otro, "parte_de")
        # moverlo deja la arista vieja como `replaced` y la nueva activa
        assert store.set_parent(c, 1, hotel, otro)
        assert store.parent_of(c, 1, hotel)[0] == otro  # type: ignore[index]
        assert store.children_of(c, 1, beca) == []
        # ciclo: el padre no puede colgar de su hijo
        store.set_parent(c, 1, otro, beca)
        with pytest.raises(ValueError, match="ciclo"):
            store.set_parent(c, 1, beca, hotel)
        assert store.clear_parent(c, 1, hotel) and store.parent_of(c, 1, hotel) is None


def test_un_padre_con_hijos_vivos_no_se_cierra_solo(conn: Any) -> None:
    padre = asunto("Programa de intercambio", kind="programa")
    hijo = asunto("Alojamiento del intercambio")
    vencido = date.today() - timedelta(days=30)
    with connection() as c:
        store.set_parent(c, 1, hijo, padre)
        c.execute(
            text("UPDATE mod_asuntos SET due_on = :d WHERE id = :a"), {"d": vencido, "a": padre}
        )
        store.close_expired(c, 1)
        assert store.get_asunto(c, 1, padre).status == "abierto"  # type: ignore[union-attr]
        store.record_state(c, 1, hijo, "Terminó.", closed=True, source="system")
        store.close_expired(c, 1)
        assert store.get_asunto(c, 1, padre).status == "cerrado"  # type: ignore[union-attr]


def test_agrupar_usa_un_padre_existente_y_crea_uno_nuevo(conn: Any) -> None:
    beca = asunto("Beca de viaje al congreso", kind="evento")
    a = asunto("Estadía en el hostal del centro")
    b = asunto("Reserva del vuelo de ida")
    c1 = asunto("Inscripción a materias", kind="tramite")
    c2 = asunto("Pago de la matrícula", kind="tramite")
    payload = {
        "grupos": [
            _grupo(f"A{beca}", [a, b]),
            _grupo("nuevo", [c1, c2], nombre="Semestre 2026-3", tipo="tramite"),
            _grupo(f"A{beca}", [c1], conf=0.3),  # baja confianza: no se aplica
        ]
    }
    prompts: list[str] = []
    st = asyncio.run(subasuntos.agrupar(1, apply=False, ask=_ask(payload, prompts)))
    assert len(st.grupos) == 3 and st.aplicados == []
    assert "Beca de viaje al congreso" in prompts[0] and "ORIGINÓ o ENMARCA" in prompts[0]
    st = asyncio.run(subasuntos.agrupar(1, apply=True, ask=_ask(payload)))
    with connection() as c:
        assert sorted(store.children_of(c, 1, beca)) == sorted([a, b])
        nuevo = next(x for x in st.aplicados if x.creado)
        assert store.get_asunto(c, 1, nuevo.padre_id).name == "Semestre 2026-3"  # type: ignore[arg-type,union-attr]
        assert store.parent_of(c, 1, c1)[0] == nuevo.padre_id  # type: ignore[index]


def test_agrupar_respeta_lo_que_puso_o_saco_el_duenio(conn: Any) -> None:
    beca = asunto("Beca de viaje al congreso")
    otro = asunto("Congreso de robótica")
    hotel = asunto("Estadía en el hostal del centro")
    vuelo = asunto("Reserva del vuelo de ida")
    with connection() as c:
        store.set_parent(c, 1, hotel, otro, source="manual")  # lo puso el dueño
        store.set_parent(c, 1, vuelo, beca, source="curator")
        store.clear_parent(c, 1, vuelo)  # y el dueño lo sacó
    payload = {"grupos": [_grupo(f"A{beca}", [hotel, vuelo])]}
    st = asyncio.run(subasuntos.agrupar(1, apply=True, ask=_ask(payload)))
    assert st.aplicados[0].colgados == []
    with connection() as c:
        assert store.parent_of(c, 1, hotel)[0] == otro  # type: ignore[index]
        assert store.parent_of(c, 1, vuelo) is None


def test_api_muestra_padre_e_hijos(client: TestClient) -> None:
    beca = asunto("Beca de viaje al congreso")
    hotel = asunto("Estadía en el hostal del centro")
    r = client.post(f"/asuntos/{hotel}/padre", json={"padre_id": beca})
    assert r.status_code == 200 and r.json()["padre_id"] == beca
    story = client.get(f"/asuntos/{beca}").json()
    assert [s["id"] for s in story["subasuntos"]] == [hotel] and story["asunto"]["children"] == 1
    items = {a["id"]: a for a in client.get("/asuntos").json()["items"]}
    assert (
        items[hotel]["parent_id"] == beca
        and items[hotel]["parent_name"] == "Beca de viaje al congreso"
    )
    assert client.post(f"/asuntos/{beca}/padre", json={"padre_id": hotel}).status_code == 422
    assert (
        client.post(f"/asuntos/{hotel}/padre", json={"padre_id": None}).json()["padre_id"] is None
    )


def test_subasunto_y_relate_aceptan_el_nombre_exacto(conn: Any) -> None:
    """El asistente crea un asunto y en el MISMO lote mete otro adentro: todavía no sabe su id,
    así que lo nombra. Solo el nombre exacto (o alias) vale; «contiene» no."""
    from memex.modules.asuntos.cli import main

    comunidad = asunto("Uni Bloque Comunidad", kind="programa")
    ruta = asunto("Ruta emprende en bloque", kind="evento")
    otro = asunto("Proyecto Nébula", kind="proyecto")
    assert main(["subasunto", "--id", str(ruta), "--padre", "uni bloque comunidad"]) == 0
    with connection() as c:
        assert store.parent_of(c, 1, ruta) is not None
        assert store.parent_of(c, 1, ruta)[0] == comunidad  # type: ignore[index]
        assert store.ref_asunto(c, 1, f"A{otro}") == otro
        with pytest.raises(ValueError):
            store.ref_asunto(c, 1, "Uni")
    assert main(["subasunto", "--id", str(otro), "--padre", "Uni"]) == 2
    # Los demás comandos del asunto también: «crear el asunto y anotarle algo» en un solo lote.
    assert (
        main(["nota", "--id", "proyecto nébula", "--text", "llegó la orden", "--solo-anotar"]) == 0
    )
    assert main(["prioridad", "--id", "Proyecto Nébula", "--level", "alta"]) == 0
    assert main(["vence", "--id", f"A{otro}", "--date", "2026-12-01"]) == 0
    with connection() as c:
        nebula = store.get_asunto(c, 1, otro)
        assert nebula is not None and nebula.priority == "alta"
        assert [n["texto"] for n in notas.list_notas(c, 1, otro)] == ["llegó la orden"]
    assert main(["nota", "--id", "Nébula", "--text", "x", "--solo-anotar"]) == 2
    assert (
        main(
            ["relate", "--src", "Proyecto Nébula", "--dst", str(comunidad), "--type", "relacionado"]
        )
        == 0
    )
