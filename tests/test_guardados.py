"""Guardados: lo compartido desde el celular queda registrado solo, sin repetir y con lo que la
página declara de sí misma."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy import text

from memex.db import connection
from memex.guardados import pagina, store


def test_partir_saca_el_enlace_y_deja_la_nota() -> None:
    c = pagina.partir("Mira esta herramienta https://ejemplo.com/tool?x=1. para transcribir")
    assert c.url == "https://ejemplo.com/tool?x=1"
    assert c.nota == "Mira esta herramienta . para transcribir"
    assert pagina.partir("  https://ejemplo.com/a  ") == pagina.Compartido(
        "https://ejemplo.com/a", ""
    )
    assert pagina.partir("una idea suelta") == pagina.Compartido(None, "una idea suelta")
    # Entre paréntesis o al final de una frase, la puntuación no es parte del enlace.
    assert pagina.partir("(ver https://ejemplo.com/a)").url == "https://ejemplo.com/a"


def test_clave_reconoce_el_mismo_enlace_con_otro_disfraz() -> None:
    base = pagina.clave("https://ejemplo.com/post/1")
    assert pagina.clave("http://www.Ejemplo.com/post/1/") == base
    assert pagina.clave("https://ejemplo.com/post/1?utm_source=x&fbclid=abc#seccion") == base
    assert pagina.clave("https://ejemplo.com/post/1?id=7") != base
    assert pagina.clave("https://ejemplo.com/post/2") != base


def test_leer_html_prefiere_lo_que_la_pagina_declara() -> None:
    html = """
    <html><head>
      <title>  Título   de la pestaña </title>
      <meta property="og:title" content="Una herramienta &amp; algo más">
      <meta name="description" content="descripción corta">
      <meta property="og:description" content="La descripción buena">
      <meta property="og:site_name" content="Ejemplo">
    </head><body><title>no es este</title><meta name="description" content="tampoco"></body></html>
    """
    p = pagina.leer_html(html, "https://www.ejemplo.com/x")
    assert p == pagina.Pagina("Una herramienta & algo más", "Ejemplo", "La descripción buena")
    # Sin etiquetas de vista previa: el título de la pestaña y el dominio.
    p = pagina.leer_html("<title>Solo título</title>", "https://www.ejemplo.com/x")
    assert p == pagina.Pagina("Solo título", "ejemplo.com", "")
    # Una descripción larguísima se recorta.
    largo = pagina.leer_html(
        f'<meta name="description" content="{"a " * 900}">', "https://ejemplo.com"
    )
    assert len(largo.descripcion) <= pagina.MAX_DESCRIPCION and largo.descripcion.endswith("…")


def test_leer_no_abre_direcciones_de_la_red_propia(monkeypatch: pytest.MonkeyPatch) -> None:
    def nunca(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"no debía pedirse {request.url}")

    c = httpx.Client(transport=httpx.MockTransport(nunca))
    assert pagina.leer("http://127.0.0.1:8787/version", client=c) is None
    assert pagina.leer("http://192.168.1.1/", client=c) is None
    assert pagina.leer("ftp://ejemplo.com/x", client=c) is None


def test_leer_sigue_redirecciones_y_lee_la_cabecera(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pagina, "es_publica", lambda url: "interno" not in url)

    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/corto":
            return httpx.Response(302, headers={"location": "/largo"})
        if request.url.path == "/largo":
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                text='<meta property="og:title" content="Llegó">',
            )
        if request.url.path == "/a-lo-interno":
            return httpx.Response(302, headers={"location": "http://interno.local/x"})
        if request.url.path == "/pdf":
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
        return httpx.Response(403)

    c = httpx.Client(transport=httpx.MockTransport(responder))
    assert pagina.leer("https://ejemplo.com/corto", client=c) == pagina.Pagina(
        "Llegó", "ejemplo.com", ""
    )
    # Una redirección hacia la red propia no se sigue.
    assert pagina.leer("https://ejemplo.com/a-lo-interno", client=c) is None
    # Lo que no es una página queda solo con su sitio; un «prohibido» no se pudo leer.
    assert pagina.leer("https://ejemplo.com/pdf", client=c) == pagina.Pagina(sitio="ejemplo.com")
    assert pagina.leer("https://ejemplo.com/privado", client=c) is None


def _fila(guardado_id: int) -> dict[str, Any]:
    with connection() as c:
        return dict(
            c.execute(text("SELECT * FROM guardados WHERE id = :i"), {"i": guardado_id})
            .mappings()
            .one()
        )


def test_guardar_el_mismo_enlace_dos_veces_es_uno_solo() -> None:
    with connection() as c:
        a, nuevo_a = store.guardar(c, 1, "https://ejemplo.com/post/1?utm_source=x", titulo="Post")
        store.marcar(c, 1, a["id"], "visto")
        b, nuevo_b = store.guardar(c, 1, "otra vez https://www.ejemplo.com/post/1/")
        nota, nuevo_n = store.guardar(c, 1, "una idea suelta", origen="nota")
        assert (nuevo_a, nuevo_b, nuevo_n) == (True, False, True)
        assert b["id"] == a["id"] and b["estado"] == "por_revisar" and b["texto"] == "otra vez"
        assert a["lectura"] == "pendiente" and a["sitio"] == "ejemplo.com"
        assert nota["lectura"] == "sin_enlace" and nota["url"] is None
        with pytest.raises(ValueError):
            store.guardar(c, 1, "   ")
        assert store.cuenta(c, 1) == {"por_revisar": 2, "visto": 0}
        assert [g["id"] for g in store.listar(c, 1, q="idea")] == [nota["id"]]
        assert store.listar(c, 1, q="100%") == []


def test_completar_no_pisa_el_titulo_con_uno_vacio() -> None:
    with connection() as c:
        g, _ = store.guardar(c, 1, "https://ejemplo.com/a", titulo="El que mandó la app")
        store.completar(c, g["id"], pagina.Pagina("", "Ejemplo", "desc"))
        h, _ = store.guardar(c, 1, "https://ejemplo.com/b")
        store.completar(c, h["id"], None)
    fila = _fila(g["id"])
    assert (fila["titulo"], fila["sitio"], fila["descripcion"], fila["lectura"]) == (
        "El que mandó la app",
        "Ejemplo",
        "desc",
        "leida",
    )
    assert _fila(h["id"])["lectura"] == "fallo"


def test_api_guardar_listar_marcar_y_borrar(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    leidas: list[str] = []

    def leer(url: str) -> pagina.Pagina:
        leidas.append(url)
        return pagina.Pagina("Título leído", "Ejemplo", "De qué trata")

    monkeypatch.setattr(pagina, "leer", leer)

    r = client.post(
        "/guardados", json={"texto": "Mira https://ejemplo.com/tool", "origen": "compartir"}
    )
    assert r.status_code == 200 and r.json()["nuevo"] is True
    gid = r.json()["id"]
    assert leidas == ["https://ejemplo.com/tool"]  # la página se abre después de responder

    lista = client.get("/guardados").json()
    assert lista["por_revisar"] == 1 and lista["visto"] == 0
    item = lista["items"][0]
    assert (item["titulo"], item["sitio"], item["descripcion"], item["texto"]) == (
        "Título leído",
        "Ejemplo",
        "De qué trata",
        "Mira",
    )

    # Repetido: no se duplica ni se vuelve a abrir la página.
    r = client.post("/guardados", json={"texto": "https://www.ejemplo.com/tool/"})
    assert r.json()["nuevo"] is False and r.json()["id"] == gid and len(leidas) == 1

    assert client.post("/guardados", json={"texto": "  "}).status_code == 422
    assert client.post(f"/guardados/{gid}/estado", json={"estado": "visto"}).status_code == 200
    assert client.get("/guardados").json()["items"] == []
    assert [g["id"] for g in client.get("/guardados?estado=visto").json()["items"]] == [gid]
    assert [g["id"] for g in client.get("/guardados?estado=todos&q=leído").json()["items"]] == [gid]
    assert client.delete(f"/guardados/{gid}").status_code == 200
    assert client.delete(f"/guardados/{gid}").status_code == 404
    assert client.post("/guardados/999999/estado", json={"estado": "visto"}).status_code == 404
