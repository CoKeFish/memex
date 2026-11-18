"""CLI `memex-inventario` — colecciones de cosas (determinista, sin LLM).

Es la entrada del asistente: él entiende «se acabó el arroz», «compré café» o «ya leí tal libro»
y llama a estos subcomandos con los campos ya resueltos. memex guarda y, para las colecciones que
llevan compras, arma la lista de compras.

Subcomandos:
  colecciones — las colecciones con sus estados y sus campos.
  coleccion   — add | update | rm: crea una colección o cambia lo propio de ella.
  por-comprar — la lista de compras.
  list        — las cosas, por colección.
  add         — anota cosas en una colección (o actualiza las que ya estaban).
  update      — cambia una cosa.
  comprado    — «lo compré».
  rm          — borra una cosa.
  help        — resumen de los comandos.

Todos aceptan `--json` (la respuesta es la ÚLTIMA línea de stdout). Exit 0 si OK, 1 si error.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from typing import Any

from dotenv import load_dotenv

from memex.core.localtime import LOCAL_TZ, local_instant
from memex.db import connection
from memex.inventario import store
from memex.inventario.reglas import clave
from memex.logging import get_logger, setup_logging

_SUFIJO_COMPRAR = ":comprar"


def _safe(text_: str) -> str:
    enc = sys.stdout.encoding or "utf-8"
    return text_.encode(enc, errors="replace").decode(enc, errors="replace")


def _say(msg: str, *, err: bool = False) -> None:
    print(_safe(msg), file=sys.stderr if err else sys.stdout)


def _emit_json(obj: Any) -> None:
    print(_safe(json.dumps(obj, default=str, ensure_ascii=False)))


def _numero(s: str) -> float:
    return float(s.replace(",", "."))


def _numero_o_none(s: str) -> float | None:
    """`none` deja de llevar ese dato."""
    return None if s.strip().lower() in ("none", "no", "") else _numero(s)


def _dias_o_none(s: str) -> int | None:
    return None if s.strip().lower() in ("none", "no", "") else int(s)


def _ref(s: str | None) -> int | str | None:
    """Una colección dicha por número o por nombre."""
    if s is None:
        return None
    return int(s) if s.strip().isdigit() else s


def _pares(items: list[str] | None) -> dict[str, str]:
    """`--detalle talla=M --detalle color=azul` → {"talla": "M", "color": "azul"}. Un valor
    vacío (`talla=`) quita ese dato."""
    out: dict[str, str] = {}
    for it in items or []:
        k, sep, v = it.partition("=")
        if not sep or not k.strip():
            raise ValueError(f"--detalle va como campo=valor (recibí «{it}»)")
        out[k.strip()] = v.strip()
    return out


def _estado_dicho(s: str) -> dict[str, Any]:
    """`Falta:comprar` → un estado que manda la cosa a la lista de compras; `Hay` → uno que no."""
    nombre = s.strip()
    comprar = nombre.lower().endswith(_SUFIJO_COMPRAR)
    if comprar:
        nombre = nombre[: -len(_SUFIJO_COMPRAR)]
    return {"nombre": nombre.strip(), "comprar": comprar}


def _campo_dicho(s: str) -> dict[str, str]:
    """`leído el:fecha` → un campo de fecha; `autor` (o `autor:texto`) → uno de texto."""
    nombre = s.strip()
    for tipo in ("fecha", "texto"):
        if nombre.lower().endswith(f":{tipo}"):
            return {"nombre": nombre[: -len(tipo) - 1].strip(), "tipo": tipo}
    return {"nombre": nombre, "tipo": "texto"}


def _cuando(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        # Solo el día: se anota al mediodía para que no cambie de fecha con la zona horaria.
        return local_instant(date.fromisoformat(s.strip())).replace(hour=12)
    except ValueError:
        dt = datetime.fromisoformat(s.strip())
        return dt if dt.tzinfo else dt.replace(tzinfo=LOCAL_TZ)


def _cantidad_texto(c: dict[str, Any]) -> str:
    if c["cantidad"] is None:
        return ""
    return f"{c['cantidad']:g}{' ' + c['unidad'] if c['unidad'] else ''}"


def _linea(c: dict[str, Any]) -> str:
    cantidad = f" · {_cantidad_texto(c)}" if c["cantidad"] is not None else ""
    detalle = "".join(f" · {k}: {v}" for k, v in c["detalle"].items())
    nota = f" · {c['nota']}" if c["nota"] else ""
    estado = f" [{c['estado']}]" if c["estado"] else ""
    return f"#{c['id']} {c['nombre']}{estado}{cantidad}{detalle}{nota}"


def _por_que(c: dict[str, Any]) -> str:
    if c["motivo"] == "estado":
        return str(c["estado"])
    if c["motivo"] == "cantidad":
        aviso = f" (aviso en {c['minimo']:g})" if c["minimo"] else ""
        return f"quedan {_cantidad_texto(c)}{aviso}"
    cuanto = "según tus compras" if c["dura_origen"] == "estimada" else "según lo que dijiste"
    return f"suele durar {c['dura']} días ({cuanto}); se acabaría hacia el {c['se_acaba']}"


def _linea_coleccion(col: dict[str, Any]) -> str:
    estados = ", ".join(
        e["nombre"] + (" (comprar)" if e["comprar"] else "") for e in col["estados"]
    )
    campos = (
        ", ".join(c["nombre"] + (" (fecha)" if c["tipo"] == "fecha" else "") for c in col["campos"])
        or "ninguno"
    )
    return f"#{col['id']} {col['nombre']} — estados: {estados or 'ninguno'} — campos: {campos}"


_HELP = """memex-inventario — colecciones de cosas, para lo que se quiera llevar.

Una colección (cocina, armario, libros, películas) nace en blanco y define lo suyo: sus estados
(opcionales) y sus campos. Si alguno de sus estados manda a la lista de compras, la colección
lleva compras; si no, es solo un registro.

Comandos:
  colecciones  las colecciones con sus estados y sus campos
  coleccion    add | update | rm: crea una colección o cambia sus estados y campos
  por-comprar  la lista de compras
  list         las cosas, por colección (--coleccion, --estado, --q)
  add          anota cosas en una colección; si ya estaban, las actualiza
  update       cambia una cosa (--id o --name [--coleccion])
  comprado     «lo compré»: vuelve al estado de partida y se anota la fecha
  rm           borra una cosa
  help         muestra esta ayuda

Reglas:
  --json        la respuesta JSON es la ÚLTIMA línea de stdout (las previas son logs)

Flags de cada comando: memex-inventario <comando> -h"""


def _cual(p: argparse.ArgumentParser) -> None:
    p.add_argument("--user", type=int, default=1)
    p.add_argument("--id", type=int, default=None, help="El número de la cosa.")
    p.add_argument("--name", default=None, help="O su nombre (con --coleccion si está en varias).")
    p.add_argument("--coleccion", default=None, help="Su colección, para desempatar.")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memex-inventario")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("help", help="Resumen de los comandos.")

    cols = sub.add_parser("colecciones", help="Las colecciones con sus estados y campos.")
    cols.add_argument("--user", type=int, default=1)
    cols.add_argument("--json", action="store_true", dest="as_json")

    col = sub.add_parser("coleccion", help="Crea una colección o cambia lo propio de ella.")
    csub = col.add_subparsers(dest="coleccion_cmd", required=True)
    estado_help = (
        "Un estado, en orden; se repite. El primero es el de partida (el de una cosa recién "
        "anotada). Con «:comprar» al final («Falta:comprar») ese estado manda la cosa a la "
        "lista de compras."
    )
    cadd = csub.add_parser("add", help="Crea una colección.")
    cadd.add_argument("--user", type=int, default=1)
    cadd.add_argument("--name", required=True)
    cadd.add_argument("--estado", action="append", default=None, help=estado_help)
    campo_help = (
        "Un campo propio; repetible. Con «:fecha» al final («leído el:fecha») guarda una fecha "
        "(AAAA-MM-DD); sin eso, texto."
    )
    cadd.add_argument("--campo", action="append", default=None, help=campo_help)
    cadd.add_argument("--json", action="store_true", dest="as_json")
    cupd = csub.add_parser("update", help="Cambia el nombre, los estados o los campos.")
    cupd.add_argument("--user", type=int, default=1)
    cupd.add_argument("--coleccion", required=True, help="Su nombre o su número.")
    cupd.add_argument("--rename", default=None, help="Nombre nuevo.")
    cupd.add_argument(
        "--estado",
        action="append",
        default=None,
        help="La lista COMPLETA de estados, en orden (reemplaza la que había). " + estado_help,
    )
    cupd.add_argument(
        "--add-estado", action="append", default=None, help="Suma un estado al final."
    )
    cupd.add_argument(
        "--rm-estado", action="append", default=None, help="Quita un estado sin cosas."
    )
    cupd.add_argument("--add-campo", action="append", default=None, help="Suma: " + campo_help)
    cupd.add_argument("--rm-campo", action="append", default=None, help="Quita un campo y su dato.")
    cupd.add_argument("--json", action="store_true", dest="as_json")
    crm = csub.add_parser("rm", help="Borra la colección con todas sus cosas.")
    crm.add_argument("--user", type=int, default=1)
    crm.add_argument("--coleccion", required=True)
    crm.add_argument("--json", action="store_true", dest="as_json")

    pc = sub.add_parser("por-comprar", help="La lista de compras.")
    pc.add_argument("--user", type=int, default=1)
    pc.add_argument("--json", action="store_true", dest="as_json")

    lst = sub.add_parser("list", help="Las cosas, por colección.")
    lst.add_argument("--user", type=int, default=1)
    lst.add_argument("--coleccion", default=None, help="Solo esta colección.")
    lst.add_argument("--estado", default=None, help="Solo las que están en este estado.")
    lst.add_argument("--q", default=None, help="Busca en nombre, colección, estado, nota, detalle.")
    lst.add_argument("--json", action="store_true", dest="as_json")

    add = sub.add_parser("add", help="Anota cosas (o actualiza las que ya estaban).")
    add.add_argument("--user", type=int, default=1)
    add.add_argument(
        "--name", action="append", required=True, help="El nombre; se repite para varias cosas."
    )
    add.add_argument("--coleccion", default=None, help="En qué colección van.")
    add.add_argument("--estado", default=None, help="Uno de la colección. Default: el primero.")
    add.add_argument("--cantidad", type=_numero, default=None)
    add.add_argument("--unidad", default=None, help="kg, rollos, pares…")
    add.add_argument(
        "--avisar-en", type=_numero, default=None, help="Cuando queden estos o menos, toca comprar."
    )
    add.add_argument("--dura-dias", type=int, default=None, help="Cuántos días suele durar.")
    add.add_argument(
        "--detalle",
        action="append",
        default=None,
        help="campo=valor (talla=M); repetible. Un campo de fecha va como AAAA-MM-DD.",
    )
    add.add_argument("--nota", default=None)
    add.add_argument("--json", action="store_true", dest="as_json")

    upd = sub.add_parser("update", help="Cambia una cosa.")
    _cual(upd)
    upd.add_argument("--estado", default=None, help="Uno de los estados de su colección.")
    upd.add_argument("--cantidad", type=_numero_o_none, default=argparse.SUPPRESS)
    upd.add_argument("--unidad", default=None)
    upd.add_argument("--avisar-en", type=_numero_o_none, default=argparse.SUPPRESS)
    upd.add_argument("--dura-dias", type=_dias_o_none, default=argparse.SUPPRESS)
    upd.add_argument("--rename", default=None, help="Nombre nuevo.")
    upd.add_argument("--mover", default=None, help="La pasa a otra colección.")
    upd.add_argument(
        "--detalle", action="append", default=None, help="campo=valor; `campo=` quita."
    )
    upd.add_argument("--nota", default=None)
    upd.add_argument("--json", action="store_true", dest="as_json")

    com = sub.add_parser("comprado", help="«Lo compré»: vuelve al estado de partida.")
    _cual(com)
    com.add_argument("--cantidad", type=_numero, default=None, help="Cuánto se compró.")
    com.add_argument("--when", default=None, help="Cuándo (YYYY-MM-DD). Sin esto, ahora.")
    com.add_argument("--json", action="store_true", dest="as_json")

    rm = sub.add_parser("rm", help="Borra una cosa.")
    _cual(rm)
    rm.add_argument("--json", action="store_true", dest="as_json")
    return parser


def _cmd_colecciones(args: argparse.Namespace) -> int:
    with connection() as conn:
        cols = store.colecciones(conn, args.user)
    if args.as_json:
        _emit_json(cols)
        return 0
    if not cols:
        _say("(no hay colecciones)")
    for col in cols:
        _say(_linea_coleccion(col))
    return 0


def _cmd_coleccion(args: argparse.Namespace) -> int:
    with connection() as conn:
        if args.coleccion_cmd == "add":
            col = store.crear_coleccion(
                conn,
                args.user,
                args.name,
                estados=[_estado_dicho(e) for e in args.estado] if args.estado else None,
                campos=[_campo_dicho(c) for c in args.campo] if args.campo else None,
            )
            verbo = "creada"
        else:
            coleccion_id = store.resolver_coleccion(conn, args.user, _ref(args.coleccion) or "")
            if args.coleccion_cmd == "rm":
                col = store.una_coleccion(conn, args.user, coleccion_id)
                store.borrar_coleccion(conn, args.user, coleccion_id)
                verbo = "borrada"
            else:
                col = _actualizar_coleccion(conn, args, coleccion_id)
                verbo = "actualizada"
    if args.as_json:
        _emit_json({**col, "borrada": True} if verbo == "borrada" else col)
    else:
        _say(f"{verbo}: {_linea_coleccion(col)}")
    return 0


def _actualizar_coleccion(conn: Any, args: argparse.Namespace, coleccion_id: int) -> dict[str, Any]:
    col = store.una_coleccion(conn, args.user, coleccion_id)
    estados: list[dict[str, Any]] | None = None
    if args.estado or args.add_estado or args.rm_estado:
        estados = [_estado_dicho(e) for e in args.estado] if args.estado else list(col["estados"])
        quitar = {clave(e) for e in args.rm_estado or []}
        desconocidos = quitar - {clave(e["nombre"]) for e in estados}
        if desconocidos:
            raise ValueError(f"no hay un estado «{sorted(desconocidos)[0]}» en {col['nombre']}")
        estados = [e for e in estados if clave(e["nombre"]) not in quitar]
        estados += [_estado_dicho(e) for e in args.add_estado or []]
    campos: list[dict[str, Any]] | None = None
    if args.add_campo or args.rm_campo:
        quitar = {clave(c) for c in args.rm_campo or []}
        campos = [c for c in col["campos"] if clave(c["nombre"]) not in quitar]
        campos += [_campo_dicho(c) for c in args.add_campo or []]
    if args.rename is None and estados is None and campos is None:
        raise ValueError("no dijiste qué cambiar (--rename, --estado, --add-campo…)")
    return store.cambiar_coleccion(
        conn, args.user, coleccion_id, nombre=args.rename, estados=estados, campos=campos
    )


def _cmd_por_comprar(args: argparse.Namespace) -> int:
    with connection() as conn:
        cosas = store.por_comprar(conn, args.user)
    if args.as_json:
        _emit_json(cosas)
        return 0
    if not cosas:
        _say("No hay nada por comprar.")
    for c in cosas:
        _say(f"#{c['id']} {c['nombre']} ({c['coleccion']}): {_por_que(c)}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    with connection() as conn:
        cosas = store.listar(
            conn, args.user, coleccion=_ref(args.coleccion), estado=args.estado, q=args.q
        )
    if args.as_json:
        _emit_json(cosas)
        return 0
    if not cosas:
        _say("(nada anotado)")
    coleccion: str | None = None
    for c in cosas:
        if c["coleccion"] != coleccion:
            coleccion = c["coleccion"]
            _say(f"{coleccion}:")
        _say(f"  {_linea(c)}")
    return 0


def _cmd_add(args: argparse.Namespace) -> int:
    detalle = _pares(args.detalle) or None
    hechas: list[dict[str, Any]] = []
    with connection() as conn:  # una sola transacción: o entran todas o ninguna
        for nombre in args.name:
            cosa, nueva = store.agregar(
                conn,
                args.user,
                nombre,
                coleccion=_ref(args.coleccion),
                estado=args.estado,
                cantidad=args.cantidad,
                unidad=args.unidad,
                minimo=args.avisar_en,
                dura_dias=args.dura_dias,
                detalle=detalle,
                nota=args.nota,
                origen="cli",
            )
            hechas.append({**cosa, "nueva": nueva})
    if args.as_json:
        _emit_json(hechas[0] if len(hechas) == 1 else hechas)
        return 0
    for c in hechas:
        verbo = "anotado" if c["nueva"] else "actualizado"
        _say(f"{verbo} en {c['coleccion']}: {_linea(c)}")
    return 0


def _cambios_de(args: argparse.Namespace) -> dict[str, Any]:
    cambios: dict[str, Any] = {}
    if args.estado is not None:
        cambios["estado"] = args.estado
    if hasattr(args, "cantidad"):
        cambios["cantidad"] = args.cantidad
    if hasattr(args, "avisar_en"):
        cambios["minimo"] = args.avisar_en
    if hasattr(args, "dura_dias"):
        cambios["dura_dias"] = args.dura_dias
    if args.unidad is not None:
        cambios["unidad"] = args.unidad
    if args.rename is not None:
        cambios["nombre"] = args.rename
    if args.mover is not None:
        cambios["coleccion"] = _ref(args.mover)
    if args.detalle:
        cambios["detalle"] = _pares(args.detalle)
    if args.nota is not None:
        cambios["nota"] = args.nota
    return cambios


def _resolver(conn: Any, args: argparse.Namespace) -> int:
    return store.resolver(
        conn, args.user, cosa_id=args.id, nombre=args.name, coleccion=_ref(args.coleccion)
    )


def _cmd_update(args: argparse.Namespace) -> int:
    cambios = _cambios_de(args)
    if not cambios:
        raise ValueError("no dijiste qué cambiar (--estado, --cantidad, --rename, --mover…)")
    with connection() as conn:
        cosa = store.cambiar(conn, args.user, _resolver(conn, args), cambios, origen="cli")
    if args.as_json:
        _emit_json(cosa)
    else:
        _say(f"actualizado: {_linea(cosa)}")
    return 0


def _cmd_comprado(args: argparse.Namespace) -> int:
    with connection() as conn:
        try:
            cosa_id = _resolver(conn, args)
        except store.NoExiste:
            if args.id is not None or not args.name or args.coleccion is None:
                raise
            # Se compró algo que no estaba anotado: se anota ahora en la colección dicha.
            nueva, _ = store.agregar(
                conn, args.user, args.name, coleccion=_ref(args.coleccion), origen="cli"
            )
            cosa_id = int(nueva["id"])
        cosa = store.comprado(
            conn,
            args.user,
            cosa_id,
            cantidad=args.cantidad,
            cuando=_cuando(args.when),
            origen="cli",
        )
    if args.as_json:
        _emit_json(cosa)
    else:
        _say(f"comprado: {_linea(cosa)}")
    return 0


def _cmd_rm(args: argparse.Namespace) -> int:
    with connection() as conn:
        cosa_id = _resolver(conn, args)
        cosa = store.una(conn, args.user, cosa_id)
        store.borrar(conn, args.user, cosa_id)
    if args.as_json:
        _emit_json({"id": cosa_id, "borrado": True, "nombre": cosa["nombre"]})
    else:
        _say(f"borrado: {cosa['nombre']}")
    return 0


_COMANDOS = {
    "colecciones": _cmd_colecciones,
    "coleccion": _cmd_coleccion,
    "por-comprar": _cmd_por_comprar,
    "list": _cmd_list,
    "add": _cmd_add,
    "update": _cmd_update,
    "comprado": _cmd_comprado,
    "rm": _cmd_rm,
}


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    setup_logging()
    log = get_logger("memex.inventario.cli")

    args = _build_parser().parse_args(argv)
    if args.cmd == "help":
        _say(_HELP)
        return 0
    log.info("inventario.cli.start", cmd=args.cmd)
    # Nada se registra después de responder: con `--json` la respuesta es la última línea.
    try:
        return _COMANDOS[args.cmd](args)
    except store.Ambigua as e:
        if getattr(args, "as_json", False):
            _emit_json({"error": "ambigua", "message": str(e), "colecciones": e.colecciones})
        else:
            _say(str(e), err=True)
        return 1
    except (store.NoExiste, ValueError) as e:
        if getattr(args, "as_json", False):
            _emit_json({"error": "invalido", "message": str(e)})
        else:
            _say(str(e), err=True)
        return 1
    except Exception as e:
        log.exception("inventario.cli.fatal", exc_type=type(e).__name__, exc_msg=str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
