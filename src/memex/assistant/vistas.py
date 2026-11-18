"""Vistas para la app: lo que el asistente CONSULTÓ en el turno, como datos que la app sabe dibujar.

«¿Qué tengo mañana?» corre `memex calendario list --since … --until …`; en Telegram la respuesta
es texto, pero la app puede mostrar esa misma consulta como su agenda, con tarjetas, horas y
salidas. La vista se deriva del COMANDO que corrió (determinista: no depende de que el modelo
formatee bien), y la app vuelve a pedir los datos a la API con esos filtros.

Solo lecturas que terminaron bien; sin repetidas; a lo sumo `MAX_VISTAS`, en el orden en que el
asistente las consultó.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Sequence
from typing import Any

MAX_VISTAS = 3
_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _fecha(v: str | None) -> str | None:
    if not v:
        return None
    m = _FECHA.match(v.strip())
    return m.group(0) if m else None


def _args(cmd: str) -> tuple[list[str], dict[str, str | bool]] | None:
    """`memex <grupo> <verbo> … --flag v` → ([grupo, verbo, sueltos…], {flag: v}). Corta en la
    primera tubería o redirección (el modelo a veces agrega `| head`)."""
    try:
        toks = shlex.split(cmd, posix=True)
    except ValueError:
        return None
    for i, t in enumerate(toks):
        if t in ("|", "||", "&&", ";", ">", "2>&1"):
            toks = toks[:i]
            break
    if "memex" not in toks:
        return None
    toks = toks[toks.index("memex") + 1 :]
    pos: list[str] = []
    flags: dict[str, str | bool] = {}
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.startswith("--"):
            k, _, v = t[2:].partition("=")
            if v:
                flags[k] = v
            elif i + 1 < len(toks) and not toks[i + 1].startswith("--"):
                flags[k] = toks[i + 1]
                i += 1
            else:
                flags[k] = True
        else:
            pos.append(t)
        i += 1
    return pos, flags


def _str(flags: dict[str, str | bool], k: str) -> str | None:
    v = flags.get(k)
    return v if isinstance(v, str) and v else None


def vista_de(cmd: str) -> dict[str, Any] | None:
    """La vista de UN comando de lectura, o None si no tiene una."""
    parsed = _args(cmd)
    if parsed is None:
        return None
    pos, f = parsed
    if len(pos) < 2:
        return None
    grupo, verbo = pos[0], pos[1]
    if grupo == "calendario" and verbo == "list":
        return {
            "tipo": "agenda",
            "desde": _fecha(_str(f, "since")),
            "hasta": _fecha(_str(f, "until")),
        }
    if grupo == "tareas" and verbo == "list":
        estado = _str(f, "status")
        return {
            "tipo": "tareas",
            "vencidas": bool(f.get("overdue")),
            "hasta": _fecha(_str(f, "due-before")),
            "asunto": _str(f, "asunto"),
            "q": _str(f, "q"),
            "estado": estado if estado in ("completada", "all") else None,
        }
    if grupo == "finance" and verbo == "list":
        return {
            "tipo": "movimientos",
            "desde": _fecha(_str(f, "since")),
            "hasta": _fecha(_str(f, "until")),
            "q": _str(f, "q"),
            "categoria": _str(f, "category"),
            "direccion": _str(f, "direction"),
        }
    if grupo == "finance" and verbo == "pending":
        return {"tipo": "pagos_pendientes"}
    if grupo == "asuntos" and verbo == "show":
        ident = _str(f, "id")
        return {"tipo": "asunto", "id": int(ident)} if ident and ident.isdigit() else None
    # `asuntos list` no: el asistente lo corre casi siempre para buscar un id, no para mostrarlo.
    return None


def vistas_de(
    commands: Sequence[tuple[str, int | None]], *, propuso_cambios: bool = False
) -> list[dict[str, Any]]:
    """Un turno que propone cambios es para confirmarlos: las consultas que hizo fueron para
    encontrar ids, no para mostrarlas, y una vista ahí solo tapa los botones."""
    if propuso_cambios:
        return []
    out: list[dict[str, Any]] = []
    for cmd, code in commands:
        if code not in (0, None):
            continue
        v = vista_de(cmd)
        if v is not None and v not in out:
            out.append(v)
    return out[:MAX_VISTAS]


#: Lo que la app le dice al cerebro cuando puede mostrar vistas (Telegram no lo manda).
PISTA_VISTAS = (
    "[La app muestra en pantalla, con su propio diseño, lo que consultes con calendario list, "
    "tareas list, finance list, finance pending o asuntos show (si no propones cambios). No "
    "repitas esas listas en el texto: contesta en una o dos frases lo importante (lo que "
    "destaca, lo que choca, lo que falta) y deja el detalle a la vista.]"
)
