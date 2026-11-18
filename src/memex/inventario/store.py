"""Las tablas del inventario: colecciones, sus cosas y sus compras.

Lo general son tres piezas: la **colección**, la **cosa** y el **estado**, y sirven para cualquier
propósito: lo que hay en la cocina y toca comprar, los libros leídos, las películas vistas. Una
colección nace en blanco; lo específico lo define cada una y vive en datos, no en código:

- sus **estados** (opcionales), en orden: el primero es el de partida, el de una cosa recién
  anotada. Sin estados, la colección es una lista y sus cosas no tienen estado;
- sus **campos**: los datos propios de sus cosas (talla, autor, cuándo se leyó), cada uno de
  un tipo: texto o fecha. El `detalle` de una cosa solo acepta los campos de su colección;
- si **lleva compras**: lo decide que alguno de sus estados mande a la lista de compras. Solo en
  esas colecciones cuentan la cantidad, el punto de aviso, la duración y el «lo compré».

Las reglas (cuándo toca comprar algo) viven en `reglas.py`; acá se guardan los hechos. Pasar de un
estado que pide comprar a uno que no es una compra: se anota la fecha, y de esas fechas sale cuánto
dura cada cosa.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from memex.core.localtime import LOCAL_TZ
from memex.core.origen import origen_actual
from memex.inventario import reglas
from memex.inventario.reglas import clave, limpio

_SELECT = """
    SELECT c.id, c.nombre, c.coleccion_id, col.nombre AS coleccion, c.estado_id,
           e.nombre AS estado, COALESCE(e.comprar, FALSE) AS comprar, e.orden AS estado_orden,
           EXISTS (SELECT 1 FROM inventario_estados x
                   WHERE x.coleccion_id = c.coleccion_id AND x.comprar) AS lleva_compras,
           c.cantidad, c.unidad, c.minimo, c.dura_dias, c.repuesto_at, c.posponer_hasta,
           c.detalle, c.nota, c.origen, c.created_at, c.updated_at
    FROM inventario_cosas c
    JOIN inventario_colecciones col ON col.id = c.coleccion_id
    LEFT JOIN inventario_estados e ON e.id = c.estado_id
"""

#: Lo que `cambiar` acepta. `coleccion` y `estado` van por número o por nombre; `detalle` se
#: mezcla con el que ya había (un valor vacío quita el dato); `cantidad`, `minimo` y `dura_dias`
#: aceptan None para dejar de llevarlos.
CAMPOS = frozenset(
    {
        "nombre",
        "coleccion",
        "estado",
        "cantidad",
        "unidad",
        "minimo",
        "dura_dias",
        "detalle",
        "nota",
    }
)

#: Cuántas compras se miran por cosa para estimar la duración.
_COMPRAS = reglas.INTERVALOS + 1


class NoExiste(LookupError):
    """La cosa o la colección no está en el inventario."""


class Ambigua(LookupError):
    """El nombre está en más de una colección: hay que decir cuál."""

    def __init__(self, nombre: str, colecciones: Sequence[str]) -> None:
        self.nombre = nombre
        self.colecciones = list(colecciones)
        donde = ", ".join(self.colecciones)
        super().__init__(f"«{nombre}» está en más de una colección ({donde}): indica cuál")


def hoy_local() -> date:
    return datetime.now(LOCAL_TZ).date()


def _num(v: Any) -> float | None:
    return None if v is None else float(v)


def _origen(origen: str | None) -> str:
    """Quién lo anotó: el turno del asistente que lo pidió si lo hay; si no, la vía (app, cli)."""
    return (origen_actual() or origen or "app")[:80]


def _lista(nombres: Sequence[str]) -> str:
    return ", ".join(nombres) if nombres else "ninguno"


# ---- Colecciones ------------------------------------------------------------------------------


def _estados_de(conn: Connection, coleccion_ids: Sequence[int]) -> dict[int, list[dict[str, Any]]]:
    out: dict[int, list[dict[str, Any]]] = {i: [] for i in coleccion_ids}
    if not coleccion_ids:
        return out
    rows = conn.execute(
        text(
            "SELECT id, coleccion_id, nombre, comprar FROM inventario_estados "
            "WHERE coleccion_id = ANY(:ids) ORDER BY coleccion_id, orden, id"
        ),
        {"ids": list(coleccion_ids)},
    ).mappings()
    for r in rows:
        out[int(r["coleccion_id"])].append(
            {"id": int(r["id"]), "nombre": r["nombre"], "comprar": bool(r["comprar"])}
        )
    return out


def colecciones(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    """Las colecciones, por nombre, cada una con sus estados (en orden), sus campos y si lleva
    compras (alguno de sus estados manda a la lista de compras)."""
    rows = (
        conn.execute(
            text(
                "SELECT id, nombre, campos FROM inventario_colecciones WHERE user_id = :u "
                "ORDER BY nombre_clave"
            ),
            {"u": user_id},
        )
        .mappings()
        .all()
    )
    estados = _estados_de(conn, [int(r["id"]) for r in rows])
    return [
        {
            "id": int(r["id"]),
            "nombre": r["nombre"],
            "campos": [dict(c) for c in (r["campos"] or [])],
            "estados": estados[int(r["id"])],
            "compras": any(e["comprar"] for e in estados[int(r["id"])]),
        }
        for r in rows
    ]


def una_coleccion(conn: Connection, user_id: int, coleccion_id: int) -> dict[str, Any]:
    for c in colecciones(conn, user_id):
        if c["id"] == coleccion_id:
            return c
    raise NoExiste(f"no hay ninguna colección con el número {coleccion_id}")


def resolver_coleccion(conn: Connection, user_id: int, ref: int | str) -> int:
    """El número de la colección, dada por su número o por su nombre."""
    todas = colecciones(conn, user_id)
    for c in todas:
        if (isinstance(ref, int) and c["id"] == ref) or (
            isinstance(ref, str) and clave(c["nombre"]) == clave(ref)
        ):
            return int(c["id"])
    tienes = _lista([c["nombre"] for c in todas])
    raise NoExiste(f"no hay ninguna colección «{ref}» (colecciones: {tienes})")


def _estados_limpios(estados: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Los estados de una colección tal como se van a guardar (puede no tener ninguno). Sin
    nombres repetidos, y el primero —el de partida— no puede pedir comprar: es donde queda una
    cosa recién comprada."""
    out: list[dict[str, Any]] = []
    vistos: set[str] = set()
    for e in estados:
        nombre = limpio(str(e.get("nombre") or ""))
        if not nombre:
            raise ValueError("un estado no puede quedar sin nombre")
        if clave(nombre) in vistos:
            raise ValueError(f"el estado «{nombre}» está repetido")
        vistos.add(clave(nombre))
        ident = e.get("id")
        out.append(
            {
                "id": int(ident) if ident is not None else None,
                "nombre": nombre,
                "comprar": bool(e.get("comprar")),
            }
        )
    if out and out[0]["comprar"]:
        raise ValueError(
            f"el primer estado («{out[0]['nombre']}») es el de partida, donde queda una cosa "
            "recién comprada: no puede ser uno que pide comprar"
        )
    return out


def _campos_limpios(campos: Sequence[str | Mapping[str, Any]]) -> list[dict[str, str]]:
    """Los campos de una colección tal como se van a guardar: nombre y tipo (texto si no se
    dice), sin repetidos. Un campo puede venir como su nombre solo o como {nombre, tipo}."""
    out: list[dict[str, str]] = []
    vistos: dict[str, str] = {}
    for c in campos:
        dado: Mapping[str, Any] = c if isinstance(c, Mapping) else {"nombre": c}
        nombre = limpio(str(dado.get("nombre") or ""))
        tipo = str(dado.get("tipo") or "texto")
        if tipo not in reglas.TIPOS_DE_CAMPO:
            validos = ", ".join(reglas.TIPOS_DE_CAMPO)
            raise ValueError(f"«{tipo}» no es un tipo de campo (tipos: {validos})")
        if not nombre:
            continue
        if clave(nombre) in vistos:
            if vistos[clave(nombre)] != tipo:
                raise ValueError(f"el campo «{nombre}» aparece dos veces con tipos distintos")
            continue
        vistos[clave(nombre)] = tipo
        out.append({"nombre": nombre, "tipo": tipo})
    return out


def crear_coleccion(
    conn: Connection,
    user_id: int,
    nombre: str,
    *,
    estados: Sequence[Mapping[str, Any]] | None = None,
    campos: Sequence[str | Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Crea una colección. Nace en blanco: sin estados ni campos, salvo los que se digan."""
    nombre = limpio(nombre)
    if not nombre:
        raise ValueError("falta el nombre de la colección")
    ya = conn.execute(
        text("SELECT 1 FROM inventario_colecciones WHERE user_id = :u AND nombre_clave = :k"),
        {"u": user_id, "k": clave(nombre)},
    ).first()
    if ya is not None:
        raise ValueError(f"ya hay una colección «{nombre}»")
    finales = _estados_limpios(estados or [])
    coleccion_id = int(
        conn.execute(
            text(
                "INSERT INTO inventario_colecciones (user_id, nombre, nombre_clave, campos) "
                "VALUES (:u, :n, :k, CAST(:c AS JSONB)) RETURNING id"
            ),
            {
                "u": user_id,
                "n": nombre,
                "k": clave(nombre),
                "c": json.dumps(_campos_limpios(campos or []), ensure_ascii=False),
            },
        ).scalar_one()
    )
    for orden, e in enumerate(finales):
        conn.execute(
            text(
                "INSERT INTO inventario_estados (coleccion_id, nombre, nombre_clave, comprar, "
                "orden) VALUES (:c, :n, :k, :comprar, :o)"
            ),
            {
                "c": coleccion_id,
                "n": e["nombre"],
                "k": clave(e["nombre"]),
                "comprar": e["comprar"],
                "o": orden,
            },
        )
    return una_coleccion(conn, user_id, coleccion_id)


def _guardar_estados(
    conn: Connection, col: Mapping[str, Any], estados: Sequence[Mapping[str, Any]]
) -> None:
    """Deja los estados de la colección como la lista dada, en ese orden. Un estado de la lista
    es uno que ya existía si trae su número o, sin número, si se llama igual; los demás son
    nuevos. Los que ya no están se quitan, y las cosas que estaban en ellos quedan sin estado."""
    finales = _estados_limpios(estados)
    por_id = {e["id"]: e for e in col["estados"]}
    por_nombre = {clave(e["nombre"]): e["id"] for e in col["estados"]}
    dichos = [e["id"] for e in finales if e["id"] is not None]
    for ident in dichos:
        if ident not in por_id:
            raise ValueError(f"el estado número {ident} no es de la colección «{col['nombre']}»")
    if len(set(dichos)) != len(dichos):
        raise ValueError("el mismo estado aparece dos veces en la lista")
    tomados = set(dichos)
    for e in finales:
        if e["id"] is None:
            mismo = por_nombre.get(clave(e["nombre"]))
            if mismo is not None and mismo not in tomados:
                e["id"] = mismo
                tomados.add(mismo)
    quedan = {e["id"] for e in finales if e["id"] is not None}
    for ident in por_id:
        if ident not in quedan:
            conn.execute(text("DELETE FROM inventario_estados WHERE id = :e"), {"e": ident})
    # Los nombres se sueltan primero: así dos estados pueden intercambiar el suyo.
    conn.execute(
        text(
            "UPDATE inventario_estados SET nombre_clave = '~' || id::text WHERE coleccion_id = :c"
        ),
        {"c": col["id"]},
    )
    for orden, e in enumerate(finales):
        params = {
            "c": col["id"],
            "n": e["nombre"],
            "k": clave(e["nombre"]),
            "comprar": e["comprar"],
            "o": orden,
        }
        if e["id"] is None:
            conn.execute(
                text(
                    "INSERT INTO inventario_estados (coleccion_id, nombre, nombre_clave, "
                    "comprar, orden) VALUES (:c, :n, :k, :comprar, :o)"
                ),
                params,
            )
        else:
            conn.execute(
                text(
                    "UPDATE inventario_estados SET nombre = :n, nombre_clave = :k, "
                    "comprar = :comprar, orden = :o WHERE id = :id AND coleccion_id = :c"
                ),
                {**params, "id": e["id"]},
            )


def cambiar_coleccion(
    conn: Connection,
    user_id: int,
    coleccion_id: int,
    *,
    nombre: str | None = None,
    estados: Sequence[Mapping[str, Any]] | None = None,
    campos: Sequence[str | Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Cambia el nombre, los estados o los campos de una colección (solo lo que venga). Quitar
    un estado deja sin estado a las cosas que estaban en él; quitar un campo borra ese dato.
    El tipo de un campo no se cambia: se quita y se crea de nuevo."""
    col = una_coleccion(conn, user_id, coleccion_id)
    if nombre is not None:
        nombre = limpio(nombre)
        if not nombre:
            raise ValueError("el nombre de la colección no puede quedar vacío")
        choca = conn.execute(
            text(
                "SELECT 1 FROM inventario_colecciones WHERE user_id = :u AND nombre_clave = :k "
                "AND id <> :id"
            ),
            {"u": user_id, "k": clave(nombre), "id": coleccion_id},
        ).first()
        if choca is not None:
            raise ValueError(f"ya hay una colección «{nombre}»")
        conn.execute(
            text(
                "UPDATE inventario_colecciones SET nombre = :n, nombre_clave = :k, "
                "updated_at = NOW() WHERE id = :id"
            ),
            {"n": nombre, "k": clave(nombre), "id": coleccion_id},
        )
    if estados is not None:
        _guardar_estados(conn, col, estados)
    if campos is not None:
        finales = _campos_limpios(campos)
        previos = {clave(c["nombre"]): c for c in col["campos"]}
        for c in finales:
            previo = previos.get(clave(c["nombre"]))
            if previo is None:
                continue
            if previo["tipo"] != c["tipo"]:
                raise ValueError(
                    f"el campo «{previo['nombre']}» es de tipo {previo['tipo']} y el tipo no se "
                    "cambia: quítalo y créalo de nuevo"
                )
            # Un campo que sigue conserva cómo estaba escrito: es la llave de los datos guardados.
            c["nombre"] = previo["nombre"]
        quedan = {clave(c["nombre"]) for c in finales}
        for k, viejo in previos.items():
            if k not in quedan:
                conn.execute(
                    text(
                        "UPDATE inventario_cosas SET detalle = detalle - :k WHERE coleccion_id = :c"
                    ),
                    {"k": viejo["nombre"], "c": coleccion_id},
                )
        conn.execute(
            text(
                "UPDATE inventario_colecciones SET campos = CAST(:c AS JSONB), "
                "updated_at = NOW() WHERE id = :id"
            ),
            {"c": json.dumps(finales, ensure_ascii=False), "id": coleccion_id},
        )
    return una_coleccion(conn, user_id, coleccion_id)


def borrar_coleccion(conn: Connection, user_id: int, coleccion_id: int) -> bool:
    """Borra la colección con todas sus cosas."""
    r = conn.execute(
        text("DELETE FROM inventario_colecciones WHERE id = :id AND user_id = :u"),
        {"id": coleccion_id, "u": user_id},
    )
    return bool(r.rowcount)


def _estado(col: Mapping[str, Any], ref: int | str | None) -> dict[str, Any] | None:
    """Un estado de la colección por número o por nombre; sin decir cuál, el de partida (None
    si la colección no tiene estados)."""
    estados: list[dict[str, Any]] = col["estados"]
    if ref is None:
        return estados[0] if estados else None
    if not estados:
        raise ValueError(f"{col['nombre']} no tiene estados: se definen en la colección")
    for e in estados:
        if (isinstance(ref, int) and e["id"] == ref) or (
            isinstance(ref, str) and clave(e["nombre"]) == clave(ref)
        ):
            return e
    validos = _lista([e["nombre"] for e in estados])
    raise ValueError(f"«{ref}» no es un estado de {col['nombre']} (estados: {validos})")


def _detalle(
    col: Mapping[str, Any], previo: Mapping[str, Any], cambios: Mapping[str, Any] | None
) -> dict[str, str]:
    """El detalle de una cosa con los cambios encima. Solo valen los campos de su colección; un
    valor vacío quita el dato; el de un campo de fecha va como AAAA-MM-DD."""
    campos = {clave(c["nombre"]): c for c in col["campos"]}
    out: dict[str, str] = {}
    for k, v in previo.items():
        campo = campos.get(clave(k))
        if campo is None:
            continue
        try:
            out[campo["nombre"]] = reglas.valor_de_campo(campo["tipo"], str(v))
        except ValueError:
            continue  # venía de un campo de otro tipo (al pasar de colección): acá no vale
    for k, v in (cambios or {}).items():
        campo = campos.get(clave(str(k)))
        if campo is None:
            tiene = _lista([c["nombre"] for c in col["campos"]])
            raise ValueError(
                f"«{limpio(str(k))}» no es un campo de {col['nombre']} "
                f"(campos: {tiene}): agrégalo a la colección primero"
            )
        valor = limpio(str(v)) if v is not None else ""
        if not valor:
            out.pop(campo["nombre"], None)
            continue
        try:
            out[campo["nombre"]] = reglas.valor_de_campo(campo["tipo"], valor)
        except ValueError:
            raise ValueError(
                f"«{campo['nombre']}» es una fecha: va como AAAA-MM-DD (recibí «{valor}»)"
            ) from None
    return out


# ---- Cosas ------------------------------------------------------------------------------------


def _fila(row: Mapping[Any, Any], compras: Sequence[datetime], hoy: date) -> dict[str, Any]:
    """La fila tal como sale del módulo: números como números y lo que se deduce de ella."""
    out = {k: v for k, v in dict(row).items() if k != "compras"}
    out["cantidad"] = _num(out["cantidad"])
    out["minimo"] = _num(out["minimo"])
    out["detalle"] = dict(out["detalle"] or {})
    out.update(reglas.evaluar(out, compras, hoy, LOCAL_TZ))
    return out


def _compras_de(conn: Connection, cosa_id: int) -> list[datetime]:
    rows = conn.execute(
        text("SELECT at FROM inventario_compras WHERE cosa_id = :c ORDER BY at DESC LIMIT :n"),
        {"c": cosa_id, "n": _COMPRAS},
    ).all()
    return sorted(r[0] for r in rows)


def _cruda(conn: Connection, user_id: int, cosa_id: int, *, bloquear: bool = False) -> Any:
    row = (
        conn.execute(
            text(
                f"{_SELECT} WHERE c.id = :id AND c.user_id = :u"
                + (" FOR UPDATE OF c" if bloquear else "")
            ),
            {"id": cosa_id, "u": user_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise NoExiste(f"no hay ninguna cosa con el número {cosa_id}")
    return row


def una(conn: Connection, user_id: int, cosa_id: int, *, hoy: date | None = None) -> dict[str, Any]:
    row = _cruda(conn, user_id, cosa_id)
    return _fila(row, _compras_de(conn, cosa_id), hoy or hoy_local())


def resolver(
    conn: Connection,
    user_id: int,
    *,
    cosa_id: int | None = None,
    nombre: str | None = None,
    coleccion: int | str | None = None,
) -> int:
    """El número de la cosa, dada por su número o por su nombre (con la colección si el nombre
    está en varias). `NoExiste` / `Ambigua` si no se puede decidir."""
    if cosa_id is not None:
        return int(_cruda(conn, user_id, cosa_id)["id"])
    if not nombre or not limpio(nombre):
        raise ValueError("falta decir cuál: el número o el nombre")
    where = "c.user_id = :u AND c.nombre_clave = :n"
    params: dict[str, Any] = {"u": user_id, "n": clave(nombre)}
    donde = ""
    if coleccion is not None:
        col = una_coleccion(conn, user_id, resolver_coleccion(conn, user_id, coleccion))
        where += " AND c.coleccion_id = :c"
        params["c"] = col["id"]
        donde = f" en {col['nombre']}"
    rows = conn.execute(
        text(
            "SELECT c.id, col.nombre FROM inventario_cosas c "
            "JOIN inventario_colecciones col ON col.id = c.coleccion_id "
            f"WHERE {where} ORDER BY c.id"
        ),
        params,
    ).all()
    if not rows:
        raise NoExiste(f"«{limpio(nombre)}» no está en el inventario{donde}")
    if len(rows) > 1:
        raise Ambigua(limpio(nombre), [str(r[1]) for r in rows])
    return int(rows[0][0])


def _anotar_compra(
    conn: Connection, cosa_id: int, at: datetime, cantidad: float | None, origen: str
) -> None:
    conn.execute(
        text(
            "INSERT INTO inventario_compras (cosa_id, at, cantidad, origen) "
            "VALUES (:c, :at, :n, :o)"
        ),
        {"c": cosa_id, "at": at, "n": cantidad, "o": origen},
    )


def _validar_numeros(cantidad: float | None, minimo: float | None, dura_dias: int | None) -> None:
    if cantidad is not None and cantidad < 0:
        raise ValueError("la cantidad no puede ser negativa")
    if minimo is not None and minimo < 0:
        raise ValueError("el punto de aviso no puede ser negativo")
    if dura_dias is not None and dura_dias <= 0:
        raise ValueError("la duración va en días, mayor que cero")


def agregar(
    conn: Connection,
    user_id: int,
    nombre: str,
    *,
    coleccion: int | str | None = None,
    estado: int | str | None = None,
    cantidad: float | None = None,
    unidad: str | None = None,
    minimo: float | None = None,
    dura_dias: int | None = None,
    detalle: Mapping[str, Any] | None = None,
    nota: str | None = None,
    origen: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Anota una cosa en una colección. Devuelve la fila y si es nueva: la misma cosa en la misma
    colección es una sola, y anotarla otra vez la actualiza con lo que se diga ahora. Sin decir
    la colección solo se puede actualizar una cosa que ya esté anotada en una única colección."""
    nombre = limpio(nombre)
    if not nombre:
        raise ValueError("falta el nombre de la cosa")
    try:
        previo: int | None = resolver(conn, user_id, nombre=nombre, coleccion=coleccion)
    except NoExiste:
        if coleccion is None:
            tienes = _lista([c["nombre"] for c in colecciones(conn, user_id)])
            raise NoExiste(
                f"«{nombre}» no está anotada: di en qué colección va (colecciones: {tienes})"
            ) from None
        previo = None
    if previo is not None:
        dados: dict[str, Any] = {
            k: v
            for k, v in (
                ("estado", estado),
                ("cantidad", cantidad),
                ("unidad", unidad),
                ("minimo", minimo),
                ("dura_dias", dura_dias),
                ("detalle", detalle),
                ("nota", nota),
            )
            if v is not None
        }
        return cambiar(conn, user_id, previo, dados, origen=origen), False
    assert coleccion is not None  # sin colección y sin cosa previa ya se rechazó arriba
    col = una_coleccion(conn, user_id, resolver_coleccion(conn, user_id, coleccion))
    _validar_numeros(cantidad, minimo, dura_dias)
    de_partida = _estado(col, estado)
    cosa_id = int(
        conn.execute(
            text(
                """
                INSERT INTO inventario_cosas
                    (user_id, coleccion_id, estado_id, nombre, nombre_clave, cantidad, unidad,
                     minimo, dura_dias, detalle, nota, origen)
                VALUES (:u, :col, :estado, :nombre, :nk, :cantidad, :unidad, :minimo, :dura,
                        CAST(:detalle AS JSONB), :nota, :origen)
                RETURNING id
                """
            ),
            {
                "u": user_id,
                "col": col["id"],
                "estado": de_partida["id"] if de_partida else None,
                "nombre": nombre,
                "nk": clave(nombre),
                "cantidad": cantidad,
                "unidad": limpio(unidad or ""),
                "minimo": minimo,
                "dura": dura_dias,
                "detalle": json.dumps(_detalle(col, {}, detalle), ensure_ascii=False),
                "nota": limpio(nota or ""),
                "origen": _origen(origen),
            },
        ).scalar_one()
    )
    return una(conn, user_id, cosa_id), True


def cambiar(
    conn: Connection,
    user_id: int,
    cosa_id: int,
    cambios: Mapping[str, Any],
    *,
    origen: str | None = None,
) -> dict[str, Any]:
    """Cambia lo que venga en `cambios` (solo las claves de `CAMPOS`) y devuelve la fila. Al
    pasar la cosa a otra colección conserva el estado si allá hay uno que se llame igual (si no,
    queda en el de partida, o sin estado si esa colección no tiene) y los datos de los campos que
    la otra colección también tiene."""
    ajenos = set(cambios) - CAMPOS
    if ajenos:
        raise ValueError(f"no se puede cambiar: {', '.join(sorted(ajenos))}")
    row = _cruda(conn, user_id, cosa_id, bloquear=True)
    nuevo: dict[str, Any] = dict(row)
    nuevo["cantidad"] = _num(row["cantidad"])
    nuevo["minimo"] = _num(row["minimo"])

    col = una_coleccion(conn, user_id, int(row["coleccion_id"]))
    se_muda = False
    if "coleccion" in cambios:
        destino = resolver_coleccion(conn, user_id, cambios["coleccion"])
        if destino != col["id"]:
            col = una_coleccion(conn, user_id, destino)
            se_muda = True
    if "nombre" in cambios:
        nuevo["nombre"] = limpio(str(cambios["nombre"] or ""))
        if not nuevo["nombre"]:
            raise ValueError("el nombre no puede quedar vacío")
    if se_muda or "nombre" in cambios:
        choca = conn.execute(
            text(
                "SELECT 1 FROM inventario_cosas WHERE coleccion_id = :c AND nombre_clave = :n "
                "AND id <> :id"
            ),
            {"c": col["id"], "n": clave(nuevo["nombre"]), "id": cosa_id},
        ).first()
        if choca is not None:
            raise ValueError(f"ya hay «{nuevo['nombre']}» en {col['nombre']}")

    estado: dict[str, Any] | None
    if "estado" in cambios:
        estado = _estado(col, cambios["estado"])
    elif se_muda:
        previo = clave(row["estado"] or "")
        mismo = [e for e in col["estados"] if clave(e["nombre"]) == previo]
        estado = mismo[0] if mismo else _estado(col, None)
    else:
        estado = _estado(col, int(row["estado_id"])) if row["estado_id"] is not None else None
    estado_id = estado["id"] if estado else None

    for campo in ("cantidad", "minimo"):
        if campo in cambios:
            nuevo[campo] = _num(cambios[campo])
    if "dura_dias" in cambios:
        dura = cambios["dura_dias"]
        nuevo["dura_dias"] = None if dura is None else int(dura)
    _validar_numeros(nuevo["cantidad"], nuevo["minimo"], nuevo["dura_dias"])
    if "unidad" in cambios:
        nuevo["unidad"] = limpio(str(cambios["unidad"] or ""))
    if "nota" in cambios:
        nuevo["nota"] = limpio(str(cambios["nota"] or ""))
    detalle = _detalle(col, dict(row["detalle"] or {}), cambios.get("detalle"))

    if estado_id != row["estado_id"]:
        nuevo["posponer_hasta"] = None
        # Dejó de pedir compra pasando a otro estado: se compró.
        if row["comprar"] and estado is not None and not estado["comprar"]:
            nuevo["repuesto_at"] = datetime.now(LOCAL_TZ)
            _anotar_compra(conn, cosa_id, nuevo["repuesto_at"], None, _origen(origen))

    conn.execute(
        text(
            """
            UPDATE inventario_cosas
            SET nombre = :nombre, nombre_clave = :nk, coleccion_id = :col, estado_id = :estado,
                cantidad = :cantidad, unidad = :unidad, minimo = :minimo, dura_dias = :dura,
                repuesto_at = :repuesto, posponer_hasta = :posponer,
                detalle = CAST(:detalle AS JSONB), nota = :nota, updated_at = NOW()
            WHERE id = :id
            """
        ),
        {
            "id": cosa_id,
            "nombre": nuevo["nombre"],
            "nk": clave(nuevo["nombre"]),
            "col": col["id"],
            "estado": estado_id,
            "cantidad": nuevo["cantidad"],
            "unidad": nuevo["unidad"],
            "minimo": nuevo["minimo"],
            "dura": nuevo["dura_dias"],
            "repuesto": nuevo["repuesto_at"],
            "posponer": nuevo["posponer_hasta"],
            "detalle": json.dumps(detalle, ensure_ascii=False),
            "nota": nuevo["nota"],
        },
    )
    return una(conn, user_id, cosa_id)


def comprado(
    conn: Connection,
    user_id: int,
    cosa_id: int,
    *,
    cantidad: float | None = None,
    cuando: datetime | None = None,
    origen: str | None = None,
) -> dict[str, Any]:
    """«Lo compré»: anota la compra y la cosa vuelve al estado de partida de su colección. Si
    lleva la cuenta, lo comprado se suma; si no se dice cuánto, la cantidad queda desconocida.
    Solo vale en una colección que lleva compras."""
    if cantidad is not None and cantidad <= 0:
        raise ValueError("la cantidad comprada va mayor que cero")
    row = _cruda(conn, user_id, cosa_id, bloquear=True)
    col = una_coleccion(conn, user_id, int(row["coleccion_id"]))
    if not col["compras"]:
        raise ValueError(
            f"{col['nombre']} no lleva compras: ninguno de sus estados manda a la lista de "
            "compras. Si lo que cambió es el estado de la cosa, cámbiale el estado"
        )
    de_partida = _estado(col, None)
    at = cuando or datetime.now(LOCAL_TZ)
    previa = _num(row["cantidad"])
    nueva: float | None = None
    if previa is not None and cantidad is not None:
        nueva = max(previa, 0.0) + cantidad
    repuesto = max(at, row["repuesto_at"]) if row["repuesto_at"] else at
    _anotar_compra(conn, cosa_id, at, cantidad, _origen(origen))
    conn.execute(
        text(
            """
            UPDATE inventario_cosas
            SET estado_id = :e, cantidad = :n, repuesto_at = :r, posponer_hasta = NULL,
                updated_at = NOW()
            WHERE id = :id
            """
        ),
        {
            "id": cosa_id,
            "e": de_partida["id"] if de_partida else None,
            "n": nueva,
            "r": repuesto,
        },
    )
    return una(conn, user_id, cosa_id)


def posponer(
    conn: Connection, user_id: int, cosa_id: int, *, hoy: date | None = None
) -> dict[str, Any]:
    """«Todavía hay»: deja de sugerir por unos días algo que por duración ya debía acabarse."""
    dia = hoy or hoy_local()
    cosa = una(conn, user_id, cosa_id, hoy=dia)
    hasta = dia + timedelta(days=reglas.dias_de_espera(cosa["dura"]))
    conn.execute(
        text("UPDATE inventario_cosas SET posponer_hasta = :h, updated_at = NOW() WHERE id = :id"),
        {"h": hasta, "id": cosa_id},
    )
    return una(conn, user_id, cosa_id, hoy=dia)


def borrar(conn: Connection, user_id: int, cosa_id: int) -> bool:
    r = conn.execute(
        text("DELETE FROM inventario_cosas WHERE id = :id AND user_id = :u"),
        {"id": cosa_id, "u": user_id},
    )
    return bool(r.rowcount)


def listar(
    conn: Connection,
    user_id: int,
    *,
    coleccion: int | str | None = None,
    estado: str | None = None,
    q: str | None = None,
    hoy: date | None = None,
) -> list[dict[str, Any]]:
    """Las cosas del inventario, por colección y nombre. `estado` filtra por el nombre de un
    estado; `q` busca en el nombre, la colección, el estado, la nota y los detalles."""
    where = ["c.user_id = :u"]
    params: dict[str, Any] = {"u": user_id, "n": _COMPRAS}
    if coleccion is not None:
        where.append("c.coleccion_id = :col")
        params["col"] = resolver_coleccion(conn, user_id, coleccion)
    if estado is not None:
        where.append("e.nombre_clave = :e")
        params["e"] = clave(estado)
    if q and q.strip():
        where.append(
            "(c.nombre_clave LIKE :q OR col.nombre_clave LIKE :q OR e.nombre_clave LIKE :q "
            "OR c.nota ILIKE :q OR c.detalle::text ILIKE :q)"
        )
        escapado = clave(q).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params["q"] = f"%{escapado}%"
    select = _SELECT.replace(
        "FROM inventario_cosas c",
        """, (SELECT array_agg(u.at ORDER BY u.at)
               FROM (SELECT at FROM inventario_compras WHERE cosa_id = c.id
                     ORDER BY at DESC LIMIT :n) u) AS compras
    FROM inventario_cosas c""",
    )
    rows = conn.execute(
        text(f"{select} WHERE {' AND '.join(where)} ORDER BY col.nombre_clave, c.nombre_clave"),
        params,
    ).mappings()
    dia = hoy or hoy_local()
    return [_fila(r, list(r["compras"] or []), dia) for r in rows]


def por_comprar(conn: Connection, user_id: int, *, hoy: date | None = None) -> list[dict[str, Any]]:
    """La lista de compras: lo que su estado pide comprar, lo que bajó al punto de aviso y lo
    que está por acabarse."""
    cosas = [c for c in listar(conn, user_id, hoy=hoy) if c["motivo"]]
    return sorted(cosas, key=reglas.orden_de_compra)


__all__ = [
    "CAMPOS",
    "Ambigua",
    "NoExiste",
    "agregar",
    "borrar",
    "borrar_coleccion",
    "cambiar",
    "cambiar_coleccion",
    "colecciones",
    "comprado",
    "crear_coleccion",
    "hoy_local",
    "listar",
    "por_comprar",
    "posponer",
    "resolver",
    "resolver_coleccion",
    "una",
    "una_coleccion",
]
