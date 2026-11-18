"""Un comando `memex …` dicho en palabras, para el chat.

El dueño no quiere ver «memex identidad add --name 'X' --kind persona --email …» en Telegram
(2026-09-17: «me dice cosas de comandos»): lo que se le pide confirmar y lo que se ejecutó se
cuenta en castellano («Guardar contacto: X (persona) · ASOVEC»). El comando exacto sigue en el log
del gateway, que es donde se audita. Determinista: plantillas por verbo; lo que no tiene plantilla
sale como «<dominio> <verbo>: valor, valor».
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Mapping, Sequence

_MAX = 160

#: (`tarea` | `asunto`, id como texto) → cómo se llama. Con esto el chat muestra
#: «la tarea «Agendar la ecografía»» en vez de «la tarea #467».
Nombres = Mapping[tuple[str, str], str]


def _parse(command: str) -> tuple[list[str], dict[str, str], list[str]]:
    """(`[dominio, verbo, …posicionales]`, `{flag: valor}`, `[flags sin valor]`)."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    if tokens[:2] == ["uv", "run"]:
        tokens = tokens[2:]
    if tokens and tokens[0] == "memex":
        tokens = tokens[1:]
    words: list[str] = []
    flags: dict[str, str] = {}
    bare: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t.startswith("--"):
            key = t[2:]
            if "=" in key:
                k, v = key.split("=", 1)
                flags[k] = v
            elif i + 1 < len(tokens) and not tokens[i + 1].startswith("--"):
                flags[key] = tokens[i + 1]
                i += 1
            else:
                bare.append(key)
        else:
            words.append(t)
        i += 1
    return words, flags, bare


def _q(s: str) -> str:
    return f"«{s}»"


def _money(flags: dict[str, str]) -> str:
    amount = flags.get("amount", "?")
    cur = flags.get("currency", "")
    try:
        n = float(amount)
        amount = f"{n:,.0f}".replace(",", ".") if n == int(n) else f"{n:,.2f}"
    except ValueError:
        pass
    return f"{amount} {cur}".strip()


def _politica(f: dict[str, str], bare: list[str]) -> str:
    """«cada 30 días», «no antes del 2026-11-01», «con la cadencia normal» (`recordar`)."""
    if "normal" in bare:
        return "con la cadencia normal"
    partes = []
    if f.get("cada"):
        partes.append(f"cada {f['cada']} días")
    if f.get("desde"):
        partes.append(f"no antes del {f['desde']}")
    return " y ".join(partes) or "…"


def _ref(nombres: Nombres | None, kind: str, value: str | None) -> str:
    """Cómo nombrar una tarea o un asunto en el chat: por su nombre si se conoce (o si
    el comando ya lo trae por nombre); el número solo cuando no hay otra cosa."""
    if not value:
        return ""
    if not value.isdigit():
        return _q(value)
    nombre = (nombres or {}).get((kind, value))
    return _q(nombre) if nombre else f"#{value}"


def _valores(command: str, flag: str) -> list[str]:
    """Todos los valores de un flag que se repite (`--name arroz --name pasta`)."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    return [tokens[i + 1] for i, t in enumerate(tokens[:-1]) if t == f"--{flag}"]


_CAMPO_TAREA = {"priority": "prioridad", "categoria": "categoría", "momento": "aviso"}


def _cambios_tarea(f: dict[str, str], bare: list[str], nombres: Nombres | None) -> str:
    """Los cambios de `tareas update` en palabras (sin volcar la descripción entera)."""
    partes: list[str] = []
    for k, v in f.items():
        if k == "id":
            continue
        if k == "title":
            partes.append(f"título {_q(v)}")
        elif k == "due":
            partes.append(f"vence el {v}")
        elif k == "asunto":
            partes.append(f"pasa al asunto {_ref(nombres, 'asunto', v)}")
        elif k == "description":
            partes.append("detalle actualizado")
        else:
            partes.append(f"{_CAMPO_TAREA.get(k, k)} {v}")
    for b in bare:
        if b == "clear-due":
            partes.append("sin fecha límite")
        elif b == "clear-asunto":
            partes.append("sin asunto")
        elif b != "json":
            partes.append(b)
    return ", ".join(partes) or "…"


def describe(command: str, nombres: Nombres | None = None) -> str:
    """«memex identidad add --name 'X' --kind persona --org 'Y'» →
    «Guardar contacto: X (persona) · Y». Con `nombres`, las tareas y los asuntos se
    nombran por su título en vez de por su número."""
    words, f, bare = _parse(command)
    if len(words) < 2:
        return command[:_MAX]
    grupo, verbo = words[0], words[1]
    who = f.get("id")
    ref = f"#{who}" if who else ""
    if grupo == "tareas":
        ref = _ref(nombres, "tarea", who)
    elif grupo == "asuntos":
        ref = _ref(nombres, "asunto", who)
    elif grupo == "inventario":
        ref = _ref(nombres, "cosa", who)
    out: str | None = None

    if grupo == "identidad":
        if verbo == "add":
            partes = [p for p in (f.get("org"), f.get("email"), f.get("phone")) if p]
            kind = f" ({f['kind']})" if f.get("kind") else ""
            out = f"Guardar contacto: {f.get('name', '?')}{kind}" + (
                " · " + " · ".join(partes) if partes else ""
            )
        elif verbo == "annotate":
            out = f"Anotar en la ficha {ref}: {_q(f.get('description') or f.get('note') or '…')}"
        elif verbo in ("unify", "set-parent", "affiliate", "relate"):
            out = f"Ficha {ref}: {verbo} " + ", ".join(v for k, v in f.items() if k != "id")
    elif grupo == "finance":
        if verbo == "register":
            sentido = "ingreso" if f.get("direction") == "ingreso" else "gasto"
            cp = f" a {f['counterparty']}" if f.get("counterparty") else ""
            cat = f" ({f['category']})" if f.get("category") else ""
            out = f"Registrar {sentido}: {_money(f)}{cp}{cat}"
        elif verbo == "rubro":
            out = f"Rubro de {_q(f.get('counterparty', '?'))}: {f.get('category', '?')}"
        elif verbo == "rm":
            out = f"Borrar el pago {ref}"
        elif verbo == "set-place":
            out = f"Lugar del pago {ref}: {f.get('text') or f.get('place-id', '?')}"
        elif verbo == "subs-set":
            out = f"Suscripción {ref}: {f.get('status', '?')}"
        elif verbo == "subs-add":
            out = f"Agregar suscripción: {_q(f.get('name', '?'))}, {_money(f)}" + (
                f", renueva el {f['renews-on']}" if f.get("renews-on") else ""
            )
        elif verbo == "subs-edit":
            cambios = ", ".join(f"{k} {v}" for k, v in f.items() if k != "id")
            out = f"Corregir la suscripción {ref}: {cambios or '…'}"
        elif verbo == "resolve":
            if "undo" in bare:
                out = f"Volver a dejar pendiente el cobro {ref}"
            elif "dismiss" in bare:
                out = f"Marcar que el cobro {ref} no aplica (no cuenta como gasto)"
            else:
                out = f"Marcar el cobro {ref} como ya pagado"
    elif grupo == "tareas":
        if verbo == "add":
            due = f" (para {f['due']})" if f.get("due") else ""
            asunto = (
                f" · en el asunto {_ref(nombres, 'asunto', f['asunto'])}" if f.get("asunto") else ""
            )
            out = f"Crear tarea: {_q(f.get('title', '?'))}{due}{asunto}"
        elif verbo == "done":
            out = f"Marcar hecha la tarea {ref}"
        elif verbo == "reopen":
            out = f"Reabrir la tarea {ref}"
        elif verbo == "cancel":
            out = f"Cancelar la tarea {ref}"
        elif verbo == "update":
            out = f"Corregir la tarea {ref}: {_cambios_tarea(f, bare, nombres)}"
        elif verbo == "merge":
            out = (
                f"Fundir la tarea {_ref(nombres, 'tarea', f.get('absorb')) or '?'} en "
                f"{_ref(nombres, 'tarea', f.get('into')) or '?'}"
            )
        elif verbo == "link":
            out = f"Sumar enlace a la tarea {ref}: {f.get('url', '?')}"
        elif verbo == "recordar":
            out = f"Recordar la tarea {ref} {_politica(f, bare)}"
    elif grupo == "asuntos":
        if verbo == "add":
            kind = f" ({f['kind']})" if f.get("kind") else ""
            out = f"Abrir asunto: {_q(f.get('name', '?'))}{kind}"
        elif verbo == "plan":
            out = f"Armar el plan del asunto {ref} (busca en fuentes oficiales; tarda minutos)"
        elif verbo == "nota":
            out = f"Anotar en el asunto {ref}: {_q(f.get('text', '?'))}"
        elif verbo == "prioridad":
            out = f"Prioridad {f.get('level', '?')} al asunto {ref}"
        elif verbo == "vence":
            out = f"Plazo del asunto {ref}: {f.get('date', '?')}"
        elif verbo == "close":
            out = f"Cerrar el asunto {ref}" + (f": {_q(f['state'])}" if f.get("state") else "")
        elif verbo == "reopen":
            out = f"Reabrir el asunto {ref}"
        elif verbo in ("silence", "unsilence"):
            quien = words[2] if len(words) > 2 else ref
            out = (
                "Silenciar" if verbo == "silence" else "Dejar de silenciar"
            ) + f" el asunto #{quien}"
        elif verbo == "recordar":
            quien = words[2] if len(words) > 2 else (who or "?")
            out = f"Recordar el asunto #{quien} {_politica(f, bare)}"
        elif verbo == "rename":
            out = f"Renombrar el asunto {ref} a {_q(f.get('name', '?'))}"
        elif verbo == "relate":
            tipo = f.get("type", "?")
            out = f"Relacionar asuntos #{f.get('src', '?')} → #{f.get('dst', '?')} ({tipo})"
        elif verbo == "subasunto":
            padre = f.get("padre", "?")
            out = (
                f"Sacar el asunto {ref} del asunto donde está"
                if padre.lower() == "none"
                else f"Meter el asunto {ref} dentro del asunto {_ref(nombres, 'asunto', padre)}"
            )
        elif verbo == "dato":
            out = f"Dato del asunto {ref}: {f.get('label', '?')} = {f.get('value', '?')}"
    elif grupo == "calendario":
        if verbo == "add":
            when = " ".join(
                p for p in (f.get("date") or f.get("on"), f.get("time") or f.get("at")) if p
            )
            out = f"Agendar: {_q(f.get('title', '?'))}" + (f" · {when}" if when else "")
        elif verbo == "rm":
            out = f"Borrar el evento {ref}"
        elif verbo == "update":
            out = f"Corregir el evento {ref}"
        elif verbo in ("fijar", "fijar-regla"):
            out = f"Fijar el evento {ref}"
    elif grupo == "bienestar" and verbo == "register":
        out = f"Registrar bienestar: {f.get('activity') or f.get('category', '?')}"
    elif grupo == "inventario":
        cual = ref or _q(f.get("name", "?"))
        donde = f" ({f['coleccion']})" if f.get("coleccion") else ""
        if verbo == "coleccion":
            accion = words[2] if len(words) > 2 else ""
            estados = ", ".join(e.removesuffix(":comprar") for e in _valores(command, "estado"))
            if accion == "add":
                out = f"Crear la colección {_q(f.get('name', '?'))}" + (
                    f" con los estados: {estados}" if estados else ""
                )
            elif accion == "rm":
                out = f"Borrar la colección {_q(f.get('coleccion', '?'))} con todas sus cosas"
            elif accion == "update":
                partes = [
                    f"se llamará {_q(f['rename'])}" if f.get("rename") else "",
                    f"estados: {estados}" if estados else "",
                    *(f"nuevo estado {_q(v)}" for v in _valores(command, "add-estado")),
                    *(f"sin el estado {_q(v)}" for v in _valores(command, "rm-estado")),
                    *(
                        f"nuevo campo {_q(v.removesuffix(':fecha'))}"
                        + (" (fecha)" if v.endswith(":fecha") else "")
                        for v in _valores(command, "add-campo")
                    ),
                    *(f"sin el campo {_q(v)}" for v in _valores(command, "rm-campo")),
                ]
                cambios = ", ".join(p for p in partes if p)
                out = f"Colección {_q(f.get('coleccion', '?'))}: {cambios or '…'}"
        elif verbo == "add":
            como = f" como {_q(f['estado'])}" if f.get("estado") else ""
            cosas = ", ".join(_valores(command, "name")) or "?"
            en = f" en {f['coleccion']}" if f.get("coleccion") else ""
            out = f"Anotar{en}{como}: {cosas}"
        elif verbo == "comprado":
            out = f"Marcar como comprado: {cual}{donde}"
        elif verbo == "rm":
            out = f"Borrar {cual}{donde} de sus colecciones"
        elif verbo == "update":
            otros = ", ".join(
                f"{k} {v}"
                for k, v in f.items()
                if k not in ("id", "name", "coleccion", "estado", "json", "user")
            )
            cambios = ", ".join(p for p in (f.get("estado", ""), otros) if p)
            out = f"Cambiar {cual}{donde}: {cambios or '…'}"
    elif grupo == "geo" and words[2:3] == ["add"]:
        out = f"Lugar de referencia: {f.get('name', '?')} · {f.get('address', '?')}"

    if out is None:
        valores = [v for k, v in f.items() if k not in ("json", "user")][:3]
        out = f"{grupo} {verbo}" + (": " + ", ".join(valores) if valores else "")
    return out[:_MAX]


_ID_RE = re.compile(r"\bid=\d+\s*|#\d+\s*")
_WS_RE = re.compile(r"[ \t]+")


def plain_detail(output: str, *, max_chars: int = 220) -> str:
    """La salida del CLI sin sus códigos internos, para el chat: «creada: id=1730 'X' (persona) ·
    afiliada a #1729 'Y'» → «creada: 'X' (persona) · afiliada a 'Y'». Un JSON (salida para el
    agente) no se muestra: el chat no es para leer JSON."""
    text = output.strip()
    if not text:
        return ""
    if text[0] in "{[":
        try:
            json.loads(text)
        except ValueError:
            pass
        else:
            return ""
    lines = [_WS_RE.sub(" ", _ID_RE.sub("", ln)).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("{")]
    out = " · ".join(lines[:2])
    return out[: max_chars - 1] + "…" if len(out) > max_chars else out


_ARGPARSE_ERR_RE = re.compile(r"(?:^|: )error: (.+)$", re.MULTILINE)


def failure_detail(output: str, *, max_chars: int = 300) -> str:
    """Qué le decimos a la persona cuando un comando confirmado FALLÓ. Un error de argparse
    (bloque `usage: …` + `error: …`) es ruido para el chat: se queda solo con el `error:`, en
    palabras («el comando no es válido: unrecognized arguments: --id»). Lo demás, tal cual."""
    text = output.strip()
    if not text:
        return ""
    m = _ARGPARSE_ERR_RE.search(text)
    if m and "usage:" in text:
        return f"el comando no es válido: {m.group(1).strip()}"
    return text[: max_chars - 1] + "…" if len(text) > max_chars else text


__all__ = ["describe", "failure_detail", "plain_detail"]


def nombres_de(commands: Sequence[str], user_id: int) -> dict[tuple[str, str], str]:
    """Los títulos de las tareas y los nombres de los asuntos y de las cosas del inventario
    que estos comandos tocan por NÚMERO, para decirlos en el chat. Si la base no responde, sin
    nombres (salen los números)."""
    tareas: set[int] = set()
    asuntos: set[int] = set()
    cosas: set[int] = set()
    de_grupo = {"tareas": tareas, "asuntos": asuntos, "inventario": cosas}
    for cmd in commands:
        words, f, _ = _parse(cmd)
        if len(words) < 2:
            continue
        propios = de_grupo.get(words[0])
        for key in ("id", "into", "absorb"):
            if propios is not None and f.get(key, "").isdigit():
                propios.add(int(f[key]))
        for key in ("asunto", "padre"):
            if f.get(key, "").isdigit():
                asuntos.add(int(f[key]))
    out: dict[tuple[str, str], str] = {}
    if not tareas and not asuntos and not cosas:
        return out
    try:
        from sqlalchemy import text

        from memex.db import connection

        with connection() as conn:
            for kind, table, col, ids in (
                ("tarea", "mod_tareas", "title", tareas),
                ("asunto", "mod_asuntos", "name", asuntos),
                ("cosa", "inventario_cosas", "nombre", cosas),
            ):
                if not ids:
                    continue
                rows = conn.execute(
                    text(f"SELECT id, {col} FROM {table} WHERE user_id = :u AND id = ANY(:ids)"),
                    {"u": user_id, "ids": sorted(ids)},
                ).all()
                for rid, name in rows:
                    if name:
                        out[(kind, str(rid))] = str(name)
    except Exception:
        return {}
    return out
