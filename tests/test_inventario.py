"""Inventario: colecciones que nacen en blanco y definen lo suyo (estados, campos, si llevan
compras), sus cosas, y la lista de compras de las que la llevan."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from memex.agent_cli import main as memex
from memex.assistant.brain import looks_like_write
from memex.assistant.humanize import describe, nombres_de
from memex.core.localtime import LOCAL_TZ
from memex.db import connection
from memex.inventario import reglas, store

HOY = date(2026, 3, 10)

# Lo propio de cada colección lo pone quien la crea: acá, tres con propósitos distintos.
COCINA: list[dict[str, Any]] = [
    {"nombre": "Hay"},
    {"nombre": "Queda poco", "comprar": True},
    {"nombre": "Falta", "comprar": True},
]
ARMARIO: list[dict[str, Any]] = [
    {"nombre": "Bien"},
    {"nombre": "Gastada"},
    {"nombre": "Para reemplazar", "comprar": True},
]
LIBROS: list[dict[str, Any]] = [{"nombre": "Por leer"}, {"nombre": "Leyendo"}, {"nombre": "Leído"}]


def _dia(d: date, hora: int = 12) -> datetime:
    return datetime(d.year, d.month, d.day, hora, tzinfo=LOCAL_TZ)


def _cosa(**campos: Any) -> dict[str, Any]:
    base = {
        "comprar": False,
        "lleva_compras": True,
        "dura_dias": None,
        "repuesto_at": None,
        "posponer_hasta": None,
    }
    return base | campos


# ---- reglas ---------------------------------------------------------------------------------


def test_clave_reconoce_lo_mismo_escrito_distinto() -> None:
    assert reglas.clave("  Papel   Higiénico ") == reglas.clave("papel higienico")
    assert reglas.clave("Arroz") != reglas.clave("Arroz integral")


def test_bajo_el_aviso() -> None:
    assert not reglas.bajo_el_aviso(None, 2)  # no lleva la cuenta: nunca avisa por cantidad
    assert reglas.bajo_el_aviso(0, None)  # sin punto de aviso, el aviso es quedarse en cero
    assert not reglas.bajo_el_aviso(1, None)
    assert reglas.bajo_el_aviso(2, 2)  # en el punto de aviso ya toca comprar
    assert not reglas.bajo_el_aviso(3, 2)


def test_duracion_estimada_sale_del_tiempo_entre_compras() -> None:
    d0 = _dia(date(2026, 1, 1))
    assert reglas.duracion_estimada([]) is None
    assert reglas.duracion_estimada([d0]) is None
    # Dos compras el mismo día no dicen cuánto dura.
    assert reglas.duracion_estimada([d0, d0 + timedelta(hours=3)]) is None
    assert reglas.duracion_estimada([d0, d0 + timedelta(days=30)]) == 30
    # La mediana: una compra adelantada no tuerce la cuenta. Llegan en cualquier orden.
    compras = [d0 + timedelta(days=n) for n in (61, 0, 30, 66, 96)]
    assert reglas.duracion_estimada(compras) == 30


def test_evaluar_dice_por_que_toca_comprar() -> None:
    def ev(c: dict[str, Any], compras: Sequence[datetime] = ()) -> dict[str, Any]:
        return reglas.evaluar(c, list(compras), HOY, LOCAL_TZ)

    # Lo general solo mira si el estado pide comprar, no cómo se llama.
    assert ev(_cosa(comprar=True))["motivo"] == "estado"
    assert ev(_cosa())["motivo"] is None
    # La cuenta avisa por su lado, sin tocar el estado.
    assert ev(_cosa(cantidad=2, minimo=2))["motivo"] == "cantidad"
    assert ev(_cosa(cantidad=3, minimo=2))["motivo"] is None
    assert ev(_cosa(comprar=True, cantidad=9, minimo=2))["motivo"] == "estado"

    # Dura 30 días y se compró hace 28: se acaba en 2, dentro del horizonte → ya se sugiere.
    cerca = ev(_cosa(dura_dias=30, repuesto_at=_dia(HOY - timedelta(days=28))))
    assert cerca == {
        "dura": 30,
        "dura_origen": "declarada",
        "se_acaba": HOY + timedelta(days=2),
        "motivo": "por_acabarse",
    }
    # Comprada hace 10: falta mucho.
    lejos = ev(_cosa(dura_dias=30, repuesto_at=_dia(HOY - timedelta(days=10))))
    assert lejos["motivo"] is None and lejos["se_acaba"] == HOY + timedelta(days=20)
    # «Todavía hay»: no se sugiere hasta la fecha; ese día vuelve.
    vencida = _cosa(dura_dias=30, repuesto_at=_dia(HOY - timedelta(days=40)))
    assert ev(vencida)["motivo"] == "por_acabarse"
    assert ev(vencida | {"posponer_hasta": HOY + timedelta(days=1)})["motivo"] is None
    assert ev(vencida | {"posponer_hasta": HOY})["motivo"] == "por_acabarse"

    # Sin duración declarada, la que muestran las compras.
    compras = [_dia(HOY - timedelta(days=n)) for n in (50, 30, 10)]
    estimada = ev(_cosa(repuesto_at=compras[-1]), compras)
    assert (estimada["dura"], estimada["dura_origen"]) == (20, "estimada")
    assert estimada["se_acaba"] == HOY + timedelta(days=10)
    # Sin compras ni duración no hay nada que estimar.
    assert ev(_cosa(repuesto_at=_dia(HOY)))["se_acaba"] is None


def test_en_una_coleccion_que_no_lleva_compras_nunca_toca_comprar() -> None:
    def ev(**campos: Any) -> Any:
        cosa = _cosa(lleva_compras=False, **campos)
        return reglas.evaluar(cosa, [], HOY, LOCAL_TZ)["motivo"]

    assert ev(cantidad=0, minimo=5) is None
    assert ev(dura_dias=5, repuesto_at=_dia(HOY - timedelta(days=40))) is None


def test_el_dia_de_la_compra_es_el_del_dueno_no_el_de_utc() -> None:
    # 11 p. m. del 9 en Bogotá ya es el 10 en UTC: la cuenta arranca el 9.
    de_noche = datetime(2026, 3, 10, 4, 0, tzinfo=UTC)
    r = reglas.evaluar(_cosa(dura_dias=5, repuesto_at=de_noche), [], HOY, LOCAL_TZ)
    assert r["se_acaba"] == date(2026, 3, 14)


def test_orden_de_la_lista_de_compras() -> None:
    cosas: list[dict[str, Any]] = [
        {"nombre": "Zanahoria", "motivo": "estado", "estado_orden": 1, "se_acaba": None},
        {"nombre": "café", "motivo": "por_acabarse", "se_acaba": date(2026, 3, 12)},
        {"nombre": "Arroz", "motivo": "estado", "estado_orden": 2, "se_acaba": None},
        {"nombre": "Huevos", "motivo": "cantidad", "estado_orden": 0, "se_acaba": None},
        {"nombre": "Aceite", "motivo": "por_acabarse", "se_acaba": date(2026, 3, 11)},
        {"nombre": "ajo", "motivo": "estado", "estado_orden": 1, "se_acaba": None},
    ]
    orden = [c["nombre"] for c in sorted(cosas, key=reglas.orden_de_compra)]
    # El estado más avanzado de la colección va antes; después la cuenta; después lo estimado.
    assert orden == ["Arroz", "ajo", "Zanahoria", "Huevos", "Aceite", "café"]


# ---- colecciones: nacen en blanco y cada una define lo suyo ---------------------------------


def _estados(col: dict[str, Any]) -> list[tuple[str, bool]]:
    return [(e["nombre"], e["comprar"]) for e in col["estados"]]


def _id_estado(col: dict[str, Any], nombre: str) -> int:
    return next(int(e["id"]) for e in col["estados"] if e["nombre"] == nombre)


def _campos(col: dict[str, Any]) -> list[str]:
    """Los campos de la colección; los de fecha, marcados."""
    return [c["nombre"] + (":fecha" if c["tipo"] == "fecha" else "") for c in col["campos"]]


def test_una_coleccion_nace_en_blanco() -> None:
    with connection() as c:
        vistas = store.crear_coleccion(c, 1, "Películas vistas")
        assert (vistas["estados"], vistas["campos"], vistas["compras"]) == ([], [], False)
        # Sin estados es una lista: sus cosas no tienen estado y nunca toca comprarlas.
        peli, nueva = store.agregar(c, 1, "El viaje de Chihiro", coleccion="Películas vistas")
        assert nueva and (peli["estado"], peli["estado_id"], peli["motivo"]) == (None, None, None)
        with pytest.raises(ValueError, match="no tiene estados"):
            store.agregar(c, 1, "Otra", coleccion="Películas vistas", estado="Vista")
        with pytest.raises(ValueError, match="no lleva compras"):
            store.comprado(c, 1, peli["id"])
        # Ponerle estados después no le inventa uno a lo que ya estaba; lo nuevo entra al primero.
        vistas = store.cambiar_coleccion(
            c, 1, vistas["id"], estados=[{"nombre": "Por ver"}, {"nombre": "Vista"}]
        )
        assert store.una(c, 1, peli["id"])["estado"] is None
        otra, _ = store.agregar(c, 1, "Paprika", coleccion="Películas vistas")
        assert otra["estado"] == "Por ver"
        assert store.cambiar(c, 1, peli["id"], {"estado": "vista"})["estado"] == "Vista"


def test_una_coleccion_define_sus_estados_y_sus_campos() -> None:
    with connection() as c:
        cocina = store.crear_coleccion(
            c, 1, "Cocina", estados=COCINA, campos=["marca", "Vence", "MARCA", " "]
        )
        assert _estados(cocina) == [("Hay", False), ("Queda poco", True), ("Falta", True)]
        assert _campos(cocina) == ["marca", "Vence"] and cocina["compras"] is True
        # Otro propósito, otros estados: los libros no mandan nada a comprar.
        libros = store.crear_coleccion(c, 1, "Libros", estados=LIBROS, campos=["autor"])
        assert _estados(libros) == [("Por leer", False), ("Leyendo", False), ("Leído", False)]
        assert libros["compras"] is False
        assert [x["nombre"] for x in store.colecciones(c, 1)] == ["Cocina", "Libros"]

        with pytest.raises(ValueError, match="ya hay una colección"):
            store.crear_coleccion(c, 1, "cocina")
        with pytest.raises(ValueError, match="falta el nombre"):
            store.crear_coleccion(c, 1, "  ")
        with pytest.raises(ValueError, match="repetido"):
            store.crear_coleccion(c, 1, "X", estados=[{"nombre": "Sí"}, {"nombre": "si"}])
        # El de partida es donde queda lo recién comprado: no puede pedir comprar.
        with pytest.raises(ValueError, match="de partida"):
            store.crear_coleccion(c, 1, "X", estados=[{"nombre": "Falta", "comprar": True}])

        assert store.resolver_coleccion(c, 1, "LIBROS") == libros["id"]
        assert store.resolver_coleccion(c, 1, cocina["id"]) == cocina["id"]
        with pytest.raises(store.NoExiste, match="Cocina, Libros"):
            store.resolver_coleccion(c, 1, "Garaje")


def test_un_registro_como_los_libros_no_toca_la_lista_de_compras() -> None:
    with connection() as c:
        store.crear_coleccion(c, 1, "Libros", estados=LIBROS, campos=["autor"])
        libro, _ = store.agregar(
            c, 1, "Rayuela", coleccion="Libros", detalle={"autor": "Julio Cortázar"}
        )
        assert (libro["estado"], libro["motivo"]) == ("Por leer", None)
        # «Ya lo leí»: un cambio de estado, sin compra de por medio.
        leido = store.cambiar(c, 1, libro["id"], {"estado": "leido"})
        assert (leido["estado"], leido["repuesto_at"], leido["motivo"]) == ("Leído", None, None)
        assert _compras_en(c, libro["id"]) == 0
        # Ni la cuenta ni la duración la meten a la lista: la colección no lleva compras.
        store.cambiar(c, 1, libro["id"], {"cantidad": 0, "minimo": 2, "dura_dias": 1})
        assert store.por_comprar(c, 1) == []
        with pytest.raises(ValueError, match="Libros no lleva compras"):
            store.comprado(c, 1, libro["id"])
        assert [x["nombre"] for x in store.listar(c, 1, estado="Leído")] == ["Rayuela"]


def test_cambiar_los_estados_de_una_coleccion() -> None:
    with connection() as c:
        col = store.crear_coleccion(c, 1, "Armario", estados=ARMARIO)
        camisa, _ = store.agregar(c, 1, "Camisa", coleccion="Armario", estado="Gastada")
        bien, gastada = _id_estado(col, "Bien"), _id_estado(col, "Gastada")

        # Renombrar (por número), cambiar si pide comprar, reordenar y sumar uno nuevo.
        col = store.cambiar_coleccion(
            c,
            1,
            col["id"],
            estados=[
                {"id": bien, "nombre": "Como nueva"},
                {"nombre": "Prestada"},
                {"id": gastada, "nombre": "Desgastada", "comprar": True},
            ],
        )
        assert _estados(col) == [("Como nueva", False), ("Prestada", False), ("Desgastada", True)]
        # La cosa sigue en el mismo estado, con su nombre nuevo y lo que ahora significa.
        camisa = store.una(c, 1, camisa["id"])
        assert (camisa["estado"], camisa["estado_id"], camisa["motivo"]) == (
            "Desgastada",
            gastada,
            "estado",
        )
        # Dos estados pueden intercambiar el nombre; sin número se reconocen por el nombre.
        prestada = _id_estado(col, "Prestada")
        col = store.cambiar_coleccion(
            c,
            1,
            col["id"],
            estados=[
                {"id": bien, "nombre": "Prestada"},
                {"id": prestada, "nombre": "Como nueva"},
                {"nombre": "Desgastada", "comprar": True},
            ],
        )
        assert _estados(col) == [("Prestada", False), ("Como nueva", False), ("Desgastada", True)]
        assert (_id_estado(col, "Prestada"), _id_estado(col, "Desgastada")) == (bien, gastada)
        with pytest.raises(ValueError, match="dos veces"):
            store.cambiar_coleccion(
                c, 1, col["id"], estados=[{"id": bien, "nombre": "A"}, {"id": bien, "nombre": "B"}]
            )
        with pytest.raises(ValueError, match="no es de la colección"):
            store.cambiar_coleccion(c, 1, col["id"], estados=[{"id": 999_999, "nombre": "X"}])

        # Quitar un estado deja sin estado a lo que estaba en él; y sin ninguno que mande a
        # comprar, la colección deja de llevar compras.
        col = store.cambiar_coleccion(c, 1, col["id"], estados=[{"nombre": "Prestada"}])
        assert _estados(col) == [("Prestada", False)] and col["compras"] is False
        camisa = store.una(c, 1, camisa["id"])
        assert (camisa["estado"], camisa["motivo"]) == (None, None)
        # Y puede quedarse sin estados.
        assert store.cambiar_coleccion(c, 1, col["id"], estados=[])["estados"] == []

        assert store.cambiar_coleccion(c, 1, col["id"], nombre="Clóset")["nombre"] == "Clóset"
        store.crear_coleccion(c, 1, "Cocina")
        with pytest.raises(ValueError, match="ya hay una colección"):
            store.cambiar_coleccion(c, 1, col["id"], nombre="cocina")


def test_el_detalle_solo_acepta_los_campos_de_la_coleccion() -> None:
    with connection() as c:
        col = store.crear_coleccion(c, 1, "Armario", campos=["Talla", "color"])
        camisa, _ = store.agregar(
            c, 1, "Camisa", coleccion="Armario", detalle={"talla": "M", "COLOR": "  "}
        )
        # El dato queda bajo el campo como lo escribió la colección; lo vacío no se guarda.
        assert camisa["detalle"] == {"Talla": "M"}
        with pytest.raises(ValueError, match=r"no es un campo de Armario \(campos: Talla, color\)"):
            store.cambiar(c, 1, camisa["id"], {"detalle": {"vence": "2027"}})
        r = store.cambiar(c, 1, camisa["id"], {"detalle": {"color": "blanco", "Talla": ""}})
        assert r["detalle"] == {"color": "blanco"}  # se mezcla; el valor vacío quita el dato

        # Sumar un campo no toca lo guardado; quitarlo borra ese dato de las cosas.
        col = store.cambiar_coleccion(c, 1, col["id"], campos=["COLOR", "marca"])
        assert _campos(col) == ["color", "marca"]  # el que sigue conserva cómo estaba escrito
        store.cambiar(c, 1, camisa["id"], {"detalle": {"marca": "Acme"}})
        store.cambiar_coleccion(c, 1, col["id"], campos=["marca"])
        assert store.una(c, 1, camisa["id"])["detalle"] == {"marca": "Acme"}


def test_un_campo_de_fecha_guarda_fechas() -> None:
    with connection() as c:
        libros = store.crear_coleccion(
            c,
            1,
            "Libros",
            estados=LIBROS,
            campos=["autor", {"nombre": "Leído el", "tipo": "fecha"}],
        )
        assert _campos(libros) == ["autor", "Leído el:fecha"]
        libro, _ = store.agregar(
            c,
            1,
            "Rayuela",
            coleccion="Libros",
            estado="Leído",
            detalle={"autor": "Julio Cortázar", "leído el": " 2026-11-02 "},
        )
        assert libro["detalle"] == {"autor": "Julio Cortázar", "Leído el": "2026-11-02"}
        # Lo que no es una fecha no entra: el error dice cómo va.
        with pytest.raises(ValueError, match=r"«Leído el» es una fecha: va como AAAA-MM-DD"):
            store.cambiar(c, 1, libro["id"], {"detalle": {"leído el": "el martes"}})
        with pytest.raises(ValueError, match="es una fecha"):
            store.cambiar(c, 1, libro["id"], {"detalle": {"leído el": "2026-02-30"}})
        assert store.cambiar(c, 1, libro["id"], {"detalle": {"leído el": ""}})["detalle"] == {
            "autor": "Julio Cortázar"
        }

        # El tipo de un campo no se cambia: se quita y se crea de nuevo.
        with pytest.raises(ValueError, match="el tipo no se cambia"):
            store.cambiar_coleccion(
                c, 1, libros["id"], campos=[{"nombre": "autor", "tipo": "fecha"}, "Leído el"]
            )
        with pytest.raises(ValueError, match="no es un tipo de campo"):
            store.cambiar_coleccion(c, 1, libros["id"], campos=[{"nombre": "x", "tipo": "número"}])
        with pytest.raises(ValueError, match="tipos distintos"):
            store.crear_coleccion(
                c, 1, "X", campos=["cuando", {"nombre": "Cuando", "tipo": "fecha"}]
            )

        # Al pasar a otra colección, un texto que no es fecha no entra a un campo de fecha.
        store.crear_coleccion(c, 1, "Prestados", campos=[{"nombre": "autor", "tipo": "fecha"}])
        store.cambiar(c, 1, libro["id"], {"detalle": {"leído el": "2026-11-02"}})
        assert store.cambiar(c, 1, libro["id"], {"coleccion": "Prestados"})["detalle"] == {}


def test_borrar_una_coleccion_se_lleva_sus_cosas() -> None:
    with connection() as c:
        col = store.crear_coleccion(c, 1, "Cocina", estados=COCINA)
        arroz, _ = store.agregar(c, 1, "Arroz", coleccion="Cocina")
        store.comprado(c, 1, arroz["id"])
        c.execute(text("INSERT INTO users (id, email, display_name) VALUES (2, 'o@local', 'o')"))
        assert store.borrar_coleccion(c, 2, col["id"]) is False  # no es de esa persona
        assert store.borrar_coleccion(c, 1, col["id"]) is True
        assert store.listar(c, 1) == [] and store.colecciones(c, 1) == []
        assert c.execute(text("SELECT count(*) FROM inventario_estados")).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM inventario_compras")).scalar_one() == 0


# ---- cosas ------------------------------------------------------------------------------------


def _compras_en(c: Any, cosa_id: int) -> int:
    return int(
        c.execute(
            text("SELECT count(*) FROM inventario_compras WHERE cosa_id = :i"), {"i": cosa_id}
        ).scalar_one()
    )


def test_la_misma_cosa_en_la_misma_coleccion_es_una_sola() -> None:
    with connection() as c:
        store.crear_coleccion(c, 1, "Baño", estados=COCINA)
        store.crear_coleccion(c, 1, "Bodega")
        a, nueva_a = store.agregar(c, 1, "Papel higiénico", coleccion="Baño")
        b, nueva_b = store.agregar(c, 1, "papel  higienico", coleccion="baño", estado="queda poco")
        _, nueva_o = store.agregar(c, 1, "Papel higiénico", coleccion="Bodega")
        assert (nueva_a, nueva_b, nueva_o) == (True, False, True)
        assert a["estado"] == "Hay"  # recién anotada: el estado de partida de su colección
        assert b["id"] == a["id"] and b["estado"] == "Queda poco" and b["coleccion"] == "Baño"
        assert b["nombre"] == "Papel higiénico"
        with pytest.raises(ValueError, match="falta el nombre"):
            store.agregar(c, 1, "   ", coleccion="Baño")
        # El estado tiene que ser uno de la colección: el error dice cuáles hay.
        with pytest.raises(ValueError, match=r"no es un estado de Baño \(estados: Hay, Queda poco"):
            store.agregar(c, 1, "Jabón", coleccion="Baño", estado="Gastada")
        with pytest.raises(store.NoExiste, match="no hay ninguna colección «Garaje»"):
            store.agregar(c, 1, "Jabón", coleccion="Garaje")
        # Sin colección y el nombre en dos: no se adivina.
        with pytest.raises(store.Ambigua) as e:
            store.agregar(c, 1, "papel higiénico", nota="x")
        assert sorted(e.value.colecciones) == ["Baño", "Bodega"]


def test_sin_coleccion_solo_se_actualiza_lo_que_ya_esta_anotado() -> None:
    with connection() as c:
        store.crear_coleccion(c, 1, "Cocina", estados=COCINA)
        arroz, _ = store.agregar(c, 1, "Arroz", coleccion="Cocina")
        # «Falta arroz», dicho sin colección, es el arroz de la cocina.
        misma, nueva = store.agregar(c, 1, "arroz", estado="Falta")
        assert not nueva and misma["id"] == arroz["id"] and misma["motivo"] == "estado"
        # Algo que no está en ningún lado necesita su colección: el error dice cuáles hay.
        with pytest.raises(store.NoExiste, match=r"di en qué colección va \(colecciones: Cocina\)"):
            store.agregar(c, 1, "Pilas AA", estado="Falta")


def test_pasar_a_un_estado_que_no_pide_comprar_es_una_compra() -> None:
    with connection() as c:
        store.crear_coleccion(c, 1, "Armario", estados=ARMARIO)
        tenis, _ = store.agregar(c, 1, "Tenis", coleccion="Armario")
        tid = tenis["id"]
        # Entre estados que no piden comprar no hay compra.
        assert store.cambiar(c, 1, tid, {"estado": "Gastada"})["motivo"] is None
        assert _compras_en(c, tid) == 0
        r = store.cambiar(c, 1, tid, {"estado": "Para reemplazar"})
        assert r["motivo"] == "estado" and r["repuesto_at"] is None
        # Volver a uno que no pide comprar: se compraron.
        r = store.cambiar(c, 1, tid, {"estado": "Gastada"})
        assert r["motivo"] is None and r["repuesto_at"] is not None and _compras_en(c, tid) == 1
        # «Lo compré» deja la cosa en el estado de partida de su colección.
        store.cambiar(c, 1, tid, {"estado": "Para reemplazar"})
        r = store.comprado(c, 1, tid)
        assert r["estado"] == "Bien" and _compras_en(c, tid) == 2


def test_la_cuenta_avisa_sin_cambiar_el_estado() -> None:
    with connection() as c:
        store.crear_coleccion(c, 1, "Baño", estados=COCINA)
        r, _ = store.agregar(
            c, 1, "Rollos", coleccion="Baño", cantidad=6, unidad="rollos", minimo=2
        )
        rid = r["id"]
        assert (r["estado"], r["cantidad"], r["minimo"], r["motivo"]) == ("Hay", 6.0, 2.0, None)
        # Bajar al punto de aviso la mete a la lista; el estado lo sigue diciendo la persona.
        r = store.cambiar(c, 1, rid, {"cantidad": 2})
        assert (r["estado"], r["motivo"]) == ("Hay", "cantidad")
        assert store.cambiar(c, 1, rid, {"minimo": 1})["motivo"] is None
        # Lo comprado se suma; sin decir cuánto, la cantidad queda desconocida y deja de avisar.
        assert store.comprado(c, 1, rid, cantidad=4)["cantidad"] == 6.0
        r = store.comprado(c, 1, rid)
        assert (r["cantidad"], r["motivo"]) == (None, None)
        r = store.cambiar(c, 1, rid, {"cantidad": 0, "minimo": None})
        assert r["motivo"] == "cantidad"  # sin punto de aviso, avisa al quedar en cero
        with pytest.raises(ValueError):
            store.cambiar(c, 1, rid, {"cantidad": -1})
        with pytest.raises(ValueError):
            store.cambiar(c, 1, rid, {"dura_dias": 0})
        with pytest.raises(ValueError):
            store.comprado(c, 1, rid, cantidad=0)
        with pytest.raises(ValueError):
            store.cambiar(c, 1, rid, {"user_id": 2})


def test_renombrar_y_pasar_a_otra_coleccion() -> None:
    with connection() as c:
        store.crear_coleccion(c, 1, "Armario", estados=ARMARIO, campos=["talla", "color"])
        store.crear_coleccion(
            c,
            1,
            "Maleta",
            estados=[{"nombre": "Lista"}, {"nombre": "gastada"}],
            campos=["Color"],
        )
        store.crear_coleccion(c, 1, "Donar")
        camisa, _ = store.agregar(
            c,
            1,
            "Camisa blanca",
            coleccion="Armario",
            estado="Gastada",
            detalle={"talla": "M", "color": "blanco"},
        )
        store.agregar(c, 1, "Camisa azul", coleccion="Armario")
        cid = camisa["id"]
        with pytest.raises(ValueError, match="ya hay «camisa AZUL» en Armario"):
            store.cambiar(c, 1, cid, {"nombre": "camisa AZUL"})
        # A otra colección: conserva el estado que allá se llama igual y los campos en común.
        r = store.cambiar(c, 1, cid, {"coleccion": "maleta", "nota": " viaje "})
        assert (r["coleccion"], r["estado"], r["nota"]) == ("Maleta", "gastada", "viaje")
        assert r["detalle"] == {"Color": "blanco"}
        # De vuelta, a un estado que allá no existe: queda en el de partida.
        store.cambiar(c, 1, cid, {"estado": "Lista"})
        assert store.cambiar(c, 1, cid, {"coleccion": "Armario"})["estado"] == "Bien"
        # A una colección sin estados ni campos: queda sin estado y sin esos datos.
        r = store.cambiar(c, 1, cid, {"coleccion": "Donar"})
        assert (r["estado"], r["detalle"]) == (None, {})
        with pytest.raises(store.NoExiste):
            store.cambiar(c, 1, 999_999, {"nota": "x"})
        # Lo de otra persona no existe para esta.
        c.execute(text("INSERT INTO users (id, email, display_name) VALUES (2, 'o@local', 'o')"))
        with pytest.raises(store.NoExiste):
            store.cambiar(c, 2, cid, {"nota": "x"})
        assert store.borrar(c, 2, cid) is False and store.borrar(c, 1, cid) is True


def test_comprado_anota_la_fecha_y_estima_la_duracion() -> None:
    with connection() as c:
        store.crear_coleccion(c, 1, "Cocina", estados=COCINA)
        cafe, _ = store.agregar(c, 1, "Café", coleccion="Cocina", estado="Falta")
        cid = cafe["id"]

        def hace(n: int) -> datetime:
            return _dia(store.hoy_local() - timedelta(days=n))

        store.comprado(c, 1, cid, cuando=hace(50))
        store.comprado(c, 1, cid, cuando=hace(30))
        r = store.comprado(c, 1, cid, cuando=hace(10))
        assert r["estado"] == "Hay" and r["motivo"] is None
        assert (r["dura"], r["dura_origen"]) == (20, "estimada")
        assert r["se_acaba"] == store.hoy_local() + timedelta(days=10)
        # Una compra vieja que se anota tarde no mueve la fecha de la última.
        r = store.comprado(c, 1, cid, cuando=hace(70))
        assert r["repuesto_at"] == hace(10)
        # Lo declarado gana sobre lo estimado: dura 8 días y pasaron 10 → ya debía acabarse.
        r = store.cambiar(c, 1, cid, {"dura_dias": 8})
        assert (r["dura"], r["dura_origen"], r["motivo"]) == (8, "declarada", "por_acabarse")
        # «Todavía hay»: sale de la lista por unos días; al comprarla, la espera se borra.
        assert store.posponer(c, 1, cid)["motivo"] is None
        en_espera = c.execute(
            text("SELECT posponer_hasta FROM inventario_cosas WHERE id = :i"), {"i": cid}
        ).scalar_one()
        assert en_espera == store.hoy_local() + timedelta(days=2)
        store.comprado(c, 1, cid)
        assert (
            c.execute(
                text("SELECT posponer_hasta FROM inventario_cosas WHERE id = :i"), {"i": cid}
            ).scalar_one()
            is None
        )


def test_listar_y_la_lista_de_compras() -> None:
    with connection() as c:
        store.crear_coleccion(c, 1, "Cocina", estados=COCINA, campos=["marca"])
        store.crear_coleccion(c, 1, "Armario", estados=ARMARIO, campos=["talla"])
        store.crear_coleccion(c, 1, "Libros", estados=LIBROS)
        store.agregar(c, 1, "Arroz", coleccion="Cocina", estado="Falta")
        store.agregar(c, 1, "Sal", coleccion="Cocina")
        store.agregar(c, 1, "Café", coleccion="Cocina", estado="Queda poco")
        store.agregar(c, 1, "Huevos", coleccion="Cocina", cantidad=2, minimo=6)
        store.agregar(
            c, 1, "Medias", coleccion="Armario", estado="Para reemplazar", detalle={"talla": "40"}
        )
        store.agregar(c, 1, "Rayuela", coleccion="Libros", estado="Leyendo")
        todas = store.listar(c, 1)
        assert [(x["coleccion"], x["nombre"]) for x in todas] == [
            ("Armario", "Medias"),
            ("Cocina", "Arroz"),
            ("Cocina", "Café"),
            ("Cocina", "Huevos"),
            ("Cocina", "Sal"),
            ("Libros", "Rayuela"),
        ]

        def nombres(**f: Any) -> list[str]:
            return [x["nombre"] for x in store.listar(c, 1, **f)]

        assert nombres(coleccion="cocina") == ["Arroz", "Café", "Huevos", "Sal"]
        assert nombres(estado="falta") == ["Arroz"]
        assert nombres(estado="leyendo") == ["Rayuela"]
        assert nombres(q="TALLA") == ["Medias"]
        assert nombres(q="árroz") == ["Arroz"]
        assert nombres(q="reemplazar") == ["Medias"]
        assert nombres(q="100%") == []
        # Los estados que piden comprar (el más avanzado de cada colección antes), luego la
        # cuenta. Los libros no entran: su colección no lleva compras.
        assert [(x["nombre"], x["motivo"]) for x in store.por_comprar(c, 1)] == [
            ("Arroz", "estado"),
            ("Medias", "estado"),
            ("Café", "estado"),
            ("Huevos", "cantidad"),
        ]


# ---- los comandos del asistente -------------------------------------------------------------

_COCINA_CLI = ("--estado", "Hay", "--estado", "Queda poco:comprar", "--estado", "Falta:comprar")


def _json(out: str) -> Any:
    return json.loads(out.strip().splitlines()[-1])


def _ok(capsys: pytest.CaptureFixture[str], *args: str) -> Any:
    assert memex(["inventario", *args, "--json"]) == 0
    return _json(capsys.readouterr().out)


def _falla(capsys: pytest.CaptureFixture[str], *args: str) -> str:
    assert memex(["inventario", *args, "--json"]) == 1
    return str(_json(capsys.readouterr().out)["message"])


def test_comandos_de_colecciones(capsys: pytest.CaptureFixture[str]) -> None:
    assert memex(["help"]) == 0
    assert "memex inventario coleccion add" in capsys.readouterr().out

    # Nace en blanco; lo suyo se le dice al crearla o después.
    libros = _ok(capsys, "coleccion", "add", "--name", "Libros")
    assert (libros["estados"], libros["campos"], libros["compras"]) == ([], [], False)
    r = _ok(
        capsys, "coleccion", "update", "--coleccion", "libros", "--add-estado", "Por leer",
        "--add-estado", "Leído", "--add-campo", "autor",
    )  # fmt: skip
    assert _estados(r) == [("Por leer", False), ("Leído", False)] and _campos(r) == ["autor"]
    armario = _ok(
        capsys, "coleccion", "add", "--name", "Armario", "--estado", "Bien", "--estado", "Gastada",
        "--estado", "Para reemplazar:comprar", "--campo", "talla",
    )  # fmt: skip
    assert _estados(armario) == [("Bien", False), ("Gastada", False), ("Para reemplazar", True)]
    assert armario["compras"] is True
    assert [c["nombre"] for c in _ok(capsys, "colecciones")] == ["Armario", "Libros"]

    # Sumar y quitar un estado o un campo, renombrar; la lista completa reemplaza la que había.
    r = _ok(
        capsys, "coleccion", "update", "--coleccion", "armario", "--add-estado", "Prestada",
        "--rm-estado", "gastada", "--add-campo", "color", "--rm-campo", "talla",
        "--rename", "Clóset",
    )  # fmt: skip
    assert (r["nombre"], _campos(r)) == ("Clóset", ["color"])
    assert _estados(r) == [("Bien", False), ("Para reemplazar", True), ("Prestada", False)]
    r = _ok(
        capsys, "coleccion", "update", "--coleccion", str(armario["id"]), "--estado", "Bien",
        "--estado", "Vieja:comprar",
    )  # fmt: skip
    assert _estados(r) == [("Bien", False), ("Vieja", True)]

    assert "no hay un estado" in _falla(
        capsys, "coleccion", "update", "--coleccion", "Libros", "--rm-estado", "Gastada"
    )
    assert "no dijiste qué cambiar" in _falla(
        capsys, "coleccion", "update", "--coleccion", "Libros"
    )
    assert "de partida" in _falla(
        capsys, "coleccion", "add", "--name", "Mala", "--estado", "Falta:comprar"
    )
    assert "colecciones: Clóset, Libros" in _falla(
        capsys, "coleccion", "rm", "--coleccion", "Garaje"
    )
    assert _ok(capsys, "coleccion", "rm", "--coleccion", "Clóset")["borrada"] is True
    _ok(capsys, "coleccion", "add", "--name", "Vistas")
    assert memex(["inventario", "colecciones"]) == 0
    salida = capsys.readouterr().out
    assert "Libros — estados: Por leer, Leído — campos: autor" in salida
    assert "Vistas — estados: ninguno — campos: ninguno" in salida


def test_comandos_de_cosas(capsys: pytest.CaptureFixture[str]) -> None:
    _ok(capsys, "coleccion", "add", "--name", "Cocina", *_COCINA_CLI, "--campo", "marca")
    cosas = _ok(capsys, "add", "--coleccion", "Cocina", "--name", "Arroz", "--name", "Pasta")
    assert [(c["nombre"], c["estado"], c["nueva"]) for c in cosas] == [
        ("Arroz", "Hay", True),
        ("Pasta", "Hay", True),
    ]

    # «Se acabó el arroz», por nombre y con el estado de su colección.
    assert _ok(capsys, "update", "--name", "arroz", "--estado", "falta")["estado"] == "Falta"
    # Un estado que la colección no tiene: el error dice cuáles hay.
    assert "estados: Hay, Queda poco, Falta" in _falla(
        capsys, "update", "--name", "arroz", "--estado", "Gastada"
    )
    # «Falta comprar pilas» y no está anotada: hay que decir en qué colección va.
    assert "di en qué colección va" in _falla(capsys, "add", "--name", "Pilas", "--estado", "Falta")
    _ok(capsys, "add", "--coleccion", "Cocina", "--name", "Pilas", "--estado", "Falta")
    assert [c["nombre"] for c in _ok(capsys, "por-comprar")] == ["Arroz", "Pilas"]

    # «Compré arroz y café»: el café no estaba, se anota en la colección dicha al comprarlo.
    assert memex(["inventario", "comprado", "--name", "arroz", "--when", "2026-03-01"]) == 0
    cafe = _ok(capsys, "comprado", "--name", "Café", "--coleccion", "Cocina")
    assert cafe["estado"] == "Hay" and cafe["coleccion"] == "Cocina" and cafe["repuesto_at"]
    assert "no está en el inventario" in _falla(capsys, "comprado", "--name", "Té")
    assert [c["nombre"] for c in _ok(capsys, "por-comprar")] == ["Pilas"]

    # Cuenta, punto de aviso, duración y un campo de la colección; pasar a otra colección.
    _ok(capsys, "coleccion", "add", "--name", "Despensa", *_COCINA_CLI, "--campo", "Marca")
    pasta = _ok(
        capsys, "update", "--name", "Pasta", "--cantidad", "3", "--avisar-en", "1",
        "--dura-dias", "20", "--detalle", "marca=La Ñapa", "--mover", "Despensa",
    )  # fmt: skip
    assert (pasta["cantidad"], pasta["minimo"], pasta["dura_dias"]) == (3.0, 1.0, 20)
    assert pasta["detalle"] == {"Marca": "La Ñapa"} and pasta["coleccion"] == "Despensa"
    assert "campos: Marca" in _falla(capsys, "update", "--name", "Pasta", "--detalle", "talla=M")
    assert memex(["inventario", "update", "--id", str(pasta["id"]), "--avisar-en", "none"]) == 0
    capsys.readouterr()
    assert _ok(capsys, "list", "--coleccion", "despensa")[0]["minimo"] is None

    # Errores que el asistente puede leer: no existe, no dijo qué cambiar, detalle mal escrito.
    assert "no está en el inventario" in _falla(capsys, "update", "--name", "caviar", "--nota", "x")
    assert memex(["inventario", "update", "--name", "arroz"]) == 1
    assert memex(["inventario", "update", "--name", "arroz", "--detalle", "sin-igual"]) == 1
    assert memex(["inventario", "rm", "--name", "pilas"]) == 0
    assert memex(["inventario", "rm", "--name", "pilas"]) == 1
    capsys.readouterr()

    # La salida para la persona: por colección, con el nombre del estado.
    assert memex(["inventario", "list"]) == 0
    salida = capsys.readouterr().out
    assert "Cocina:" in salida and "Arroz [Hay]" in salida and "Marca: La Ñapa" in salida


def test_comandos_para_un_registro_de_libros(capsys: pytest.CaptureFixture[str]) -> None:
    _ok(
        capsys, "coleccion", "add", "--name", "Libros", "--estado", "Por leer",
        "--estado", "Leído", "--campo", "autor",
    )  # fmt: skip
    libro = _ok(
        capsys, "add", "--coleccion", "Libros", "--name", "Rayuela", "--estado", "Leído",
        "--detalle", "autor=Julio Cortázar",
    )  # fmt: skip
    assert (libro["estado"], libro["detalle"], libro["motivo"]) == (
        "Leído",
        {"autor": "Julio Cortázar"},
        None,
    )
    _ok(capsys, "add", "--coleccion", "Libros", "--name", "Ficciones")
    assert [c["nombre"] for c in _ok(capsys, "list", "--estado", "Por leer")] == ["Ficciones"]
    assert _ok(capsys, "update", "--name", "ficciones", "--estado", "leido")["estado"] == "Leído"
    # Un campo de fecha: se crea con «:fecha» y su valor va como AAAA-MM-DD.
    r = _ok(capsys, "coleccion", "update", "--coleccion", "Libros", "--add-campo", "leído el:fecha")
    assert _campos(r) == ["autor", "leído el:fecha"]
    r = _ok(capsys, "update", "--name", "Rayuela", "--detalle", "leído el=2026-11-02")
    assert r["detalle"]["leído el"] == "2026-11-02"
    assert "va como AAAA-MM-DD" in _falla(
        capsys, "update", "--name", "Rayuela", "--detalle", "leído el=ayer"
    )
    assert memex(["inventario", "colecciones"]) == 0
    assert "campos: autor, leído el (fecha)" in capsys.readouterr().out
    # Nada de esto toca la lista de compras, y «comprado» no aplica a un registro.
    assert _ok(capsys, "por-comprar") == []
    assert "Libros no lleva compras" in _falla(capsys, "comprado", "--name", "Rayuela")
    # Una lista sin estados: la cosa se muestra sin estado.
    _ok(capsys, "coleccion", "add", "--name", "Vistas")
    _ok(capsys, "add", "--coleccion", "Vistas", "--name", "Paprika")
    assert memex(["inventario", "list", "--coleccion", "Vistas"]) == 0
    salida = capsys.readouterr().out
    assert "Paprika" in salida and "[" not in salida.split("Paprika")[1].splitlines()[0]


def test_el_asistente_no_ejecuta_las_escrituras_sin_confirmar() -> None:
    escrituras = (
        "add --coleccion c --name x",
        "update --id 1 --estado Falta",
        "comprado --id 1",
        "rm --id 1",
        "coleccion add --name Armario",
        "coleccion update --coleccion Armario --add-campo talla",
        "coleccion rm --coleccion Armario",
    )
    for escritura in escrituras:
        assert looks_like_write(f"memex inventario {escritura}")
    for lectura in ("list --json", "por-comprar --json", "colecciones --json"):
        assert not looks_like_write(f"memex inventario {lectura}")


def test_las_propuestas_se_dicen_en_palabras_y_por_nombre() -> None:
    with connection() as c:
        store.crear_coleccion(c, 1, "Cocina", estados=COCINA)
        arroz, _ = store.agregar(c, 1, "Arroz", coleccion="Cocina")
    aid = arroz["id"]
    nombres = nombres_de([f"memex inventario comprado --id {aid}"], 1)
    assert nombres == {("cosa", str(aid)): "Arroz"}
    comprado = describe(f"memex inventario comprado --id {aid}", nombres)
    assert comprado == "Marcar como comprado: «Arroz»"
    assert (
        describe(f"memex inventario update --id {aid} --estado Falta", nombres)
        == "Cambiar «Arroz»: Falta"
    )
    assert (
        describe("memex inventario add --name Rayuela --name Ficciones --coleccion Libros")
        == "Anotar en Libros: Rayuela, Ficciones"
    )
    assert (
        describe("memex inventario add --name Rayuela --coleccion Libros --estado Leído")
        == "Anotar en Libros como «Leído»: Rayuela"
    )
    assert (
        describe("memex inventario add --name arroz --estado Falta") == "Anotar como «Falta»: arroz"
    )
    assert (
        describe("memex inventario rm --name pilas --coleccion Cocina")
        == "Borrar «pilas» (Cocina) de sus colecciones"
    )
    assert (
        describe("memex inventario update --name medias --coleccion Armario --cantidad 4")
        == "Cambiar «medias» (Armario): cantidad 4"
    )
    assert describe("memex inventario coleccion add --name Libros") == "Crear la colección «Libros»"
    assert (
        describe(
            "memex inventario coleccion add --name Armario --estado Bien "
            '--estado "Para reemplazar:comprar" --campo talla'
        )
        == "Crear la colección «Armario» con los estados: Bien, Para reemplazar"
    )
    assert (
        describe(
            "memex inventario coleccion update --coleccion Armario --add-estado Prestada "
            "--rm-campo talla --rename Clóset"
        )
        == "Colección «Armario»: se llamará «Clóset», nuevo estado «Prestada», sin el campo «talla»"
    )
    assert (
        describe("memex inventario coleccion rm --coleccion Armario")
        == "Borrar la colección «Armario» con todas sus cosas"
    )
    assert (
        describe(
            'memex inventario coleccion update --coleccion Libros --add-campo "leído el:fecha"'
        )
        == "Colección «Libros»: nuevo campo «leído el» (fecha)"
    )


# ---- la API ---------------------------------------------------------------------------------


def test_api_colecciones(client: Any) -> None:
    # Nace en blanco.
    r = client.post("/inventario/colecciones", json={"nombre": "Libros"})
    assert r.status_code == 200
    libros = r.json()
    assert (libros["estados"], libros["campos"], libros["compras"]) == ([], [], False)
    r = client.post("/inventario/colecciones", json={"nombre": "Armario", "estados": ARMARIO})
    armario = r.json()
    assert [e["nombre"] for e in armario["estados"]] == ["Bien", "Gastada", "Para reemplazar"]
    assert armario["compras"] is True

    # La hoja de la colección manda la lista completa: los que traen número siguen siendo ellos.
    estados = [
        {"id": armario["estados"][0]["id"], "nombre": "Como nueva", "comprar": False},
        {"nombre": "Prestada", "comprar": False},
        {"id": armario["estados"][2]["id"], "nombre": "Para reemplazar", "comprar": True},
    ]
    r = client.patch(
        f"/inventario/colecciones/{armario['id']}",
        json={
            "nombre": "Clóset",
            "estados": estados,
            "campos": [{"nombre": "talla"}, {"nombre": "comprada el", "tipo": "fecha"}],
        },
    )
    assert r.status_code == 200
    closet = r.json()
    assert (closet["nombre"], _campos(closet)) == ("Clóset", ["talla", "comprada el:fecha"])
    assert [e["nombre"] for e in closet["estados"]] == ["Como nueva", "Prestada", "Para reemplazar"]
    assert closet["estados"][0]["id"] == armario["estados"][0]["id"]
    # Y puede volver a quedar sin estados.
    r = client.patch(f"/inventario/colecciones/{armario['id']}", json={"estados": []})
    assert r.status_code == 200 and r.json()["estados"] == [] and r.json()["compras"] is False

    todo = client.get("/inventario").json()
    assert [c["nombre"] for c in todo["colecciones"]] == ["Clóset", "Libros"]
    assert todo["cosas"] == []

    # Errores: repetida, sin nada que cambiar, primer estado que pide comprar, no existe.
    assert client.post("/inventario/colecciones", json={"nombre": "libros"}).status_code == 422
    assert client.patch(f"/inventario/colecciones/{libros['id']}", json={}).status_code == 422
    mala = {"estados": [{"nombre": "Falta", "comprar": True}]}
    assert client.patch(f"/inventario/colecciones/{libros['id']}", json=mala).status_code == 422
    assert client.patch("/inventario/colecciones/999999", json={"nombre": "X"}).status_code == 404
    assert client.delete(f"/inventario/colecciones/{libros['id']}").status_code == 200
    assert client.delete(f"/inventario/colecciones/{libros['id']}").status_code == 404


def test_api_cosas(client: Any) -> None:
    cocina = client.post(
        "/inventario/colecciones", json={"nombre": "Cocina", "estados": COCINA}
    ).json()
    hay, poco, falta = (e["id"] for e in cocina["estados"])
    despensa = client.post(
        "/inventario/colecciones",
        json={"nombre": "Despensa", "estados": COCINA, "campos": [{"nombre": "marca"}]},
    ).json()
    vistas = client.post("/inventario/colecciones", json={"nombre": "Vistas"}).json()

    r = client.post(
        "/inventario", json={"nombres": ["Arroz", "Sal", " "], "coleccion_id": cocina["id"]}
    )
    assert r.status_code == 200 and [c["nueva"] for c in r.json()] == [True, True]
    arroz = r.json()[0]["id"]
    assert r.json()[0]["estado_id"] == hay
    # En una colección sin estados la cosa no tiene estado.
    r = client.post("/inventario", json={"nombres": ["Paprika"], "coleccion_id": vistas["id"]})
    peli = r.json()[0]
    assert (peli["estado_id"], peli["estado"], peli["comprar"], peli["motivo"]) == (
        None,
        None,
        False,
        None,
    )
    assert client.post(f"/inventario/{peli['id']}/comprado").status_code == 422
    # Un campo de fecha: la ficha manda AAAA-MM-DD; otra cosa se rechaza.
    campos = [{"nombre": "vista el", "tipo": "fecha"}]
    r = client.patch(f"/inventario/colecciones/{vistas['id']}", json={"campos": campos})
    assert r.status_code == 200 and r.json()["campos"] == campos
    r = client.patch(f"/inventario/{peli['id']}", json={"detalle": {"vista el": "2026-10-31"}})
    assert r.status_code == 200 and r.json()["detalle"] == {"vista el": "2026-10-31"}
    r = client.patch(f"/inventario/{peli['id']}", json={"detalle": {"vista el": "31/10/2026"}})
    assert r.status_code == 422 and "va como AAAA-MM-DD" in r.json()["detail"]
    sin_tipo = {"campos": [{"nombre": "nota", "tipo": "número"}]}
    assert client.patch(f"/inventario/colecciones/{vistas['id']}", json=sin_tipo).status_code == 422

    # Tocar un estado de la colección en una fila.
    r = client.patch(f"/inventario/{arroz}", json={"estado_id": falta})
    assert r.status_code == 200
    assert (r.json()["estado"], r.json()["comprar"], r.json()["motivo"]) == (
        "Falta",
        True,
        "estado",
    )

    todo = client.get("/inventario").json()
    assert [(c["nombre"], c["coleccion"], c["motivo"]) for c in todo["cosas"]] == [
        ("Arroz", "Cocina", "estado"),
        ("Sal", "Cocina", None),
        ("Paprika", "Vistas", None),
    ]

    # La ficha: cuenta, aviso, duración, otra colección y un campo de esa colección.
    r = client.patch(
        f"/inventario/{arroz}",
        json={
            "cantidad": 2,
            "unidad": "kg",
            "minimo": 1,
            "dura_dias": 30,
            "coleccion_id": despensa["id"],
            "detalle": {"marca": "X"},
        },
    )
    c = r.json()
    assert (c["coleccion"], c["cantidad"], c["unidad"], c["dura"]) == ("Despensa", 2.0, "kg", 30)
    assert c["estado"] == "Falta" and c["detalle"] == {"marca": "X"}
    r = client.patch(f"/inventario/{arroz}", json={"cantidad": None, "detalle": {"marca": ""}})
    assert r.json()["cantidad"] is None and r.json()["detalle"] == {}

    r = client.post(f"/inventario/{arroz}/comprado", json={"cantidad": 4})
    assert r.status_code == 200 and r.json()["estado"] == "Hay"
    assert client.post(f"/inventario/{arroz}/comprado").status_code == 200
    assert client.post(f"/inventario/{arroz}/posponer").status_code == 200
    assert [c["motivo"] for c in client.get("/inventario").json()["cosas"]] == [None] * 3

    # Errores: nada que cambiar, estado de otra colección, campo que la colección no tiene,
    # nombre repetido en la colección, no existe.
    assert client.patch(f"/inventario/{arroz}", json={}).status_code == 422
    assert client.patch(f"/inventario/{arroz}", json={"estado_id": poco}).status_code == 422
    r = client.patch(f"/inventario/{arroz}", json={"detalle": {"talla": "M"}})
    assert r.status_code == 422 and "no es un campo de Despensa" in r.json()["detail"]
    mover = {"coleccion_id": cocina["id"], "nombre": "sal"}
    assert client.patch(f"/inventario/{arroz}", json=mover).status_code == 422
    sin_nombre = {"nombres": [" "], "coleccion_id": cocina["id"]}
    assert client.post("/inventario", json=sin_nombre).status_code == 422
    fantasma = {"nombres": ["X"], "coleccion_id": 999999}
    assert client.post("/inventario", json=fantasma).status_code == 404
    assert client.patch("/inventario/999999", json={"estado_id": hay}).status_code == 404
    assert client.post("/inventario/999999/comprado").status_code == 404
    assert client.delete(f"/inventario/{arroz}").status_code == 200
    assert client.delete(f"/inventario/{arroz}").status_code == 404
