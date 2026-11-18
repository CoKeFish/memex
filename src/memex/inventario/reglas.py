"""Las reglas del inventario, sin base de datos: cuándo una cosa entra a la lista de compras.

Lo general no sabe qué estados existen: cada colección define los suyos, y de cada estado solo
importa si manda la cosa a la lista de compras. Una colección lleva compras cuando alguno de sus
estados lo hace; en las demás (los libros leídos, las películas vistas) nada de esto aplica. Una
cosa de una colección que lleva compras toca comprarla por una de tres razones, de la más firme a
la más blanda:

- `estado`: está en un estado de su colección que pide comprar («Falta», «Para reemplazar»…).
- `cantidad`: lleva la cuenta y lo que queda bajó al punto de aviso.
- `por_acabarse`: nadie dijo nada, pero por cuánto suele durar ya debería estar acabándose. La
  duración es la que la persona declaró o, si no, la que muestran sus compras anteriores.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta, tzinfo
from itertools import pairwise
from statistics import median
from typing import Any

#: De qué tipo puede ser un campo de una colección.
TIPOS_DE_CAMPO = ("texto", "fecha")

#: Con cuántos días de anticipación entra a la lista algo que está por acabarse.
HORIZONTE_DIAS = 3
#: Cuántos intervalos entre compras (los más recientes) cuentan para estimar la duración.
INTERVALOS = 4

_ESPACIOS = re.compile(r"\s+")
_ORDEN = {"estado": 0, "cantidad": 1, "por_acabarse": 2}


def limpio(texto: str) -> str:
    """El texto como se muestra: sin espacios de sobra."""
    return _ESPACIOS.sub(" ", texto).strip()


def clave(texto: str) -> str:
    """Para reconocer lo mismo escrito distinto: sin tildes, sin mayúsculas, sin espacios de
    sobra («Papel  Higiénico» = «papel higienico»)."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )
    return limpio(sin_tildes).casefold()


def valor_de_campo(tipo: str, valor: str) -> str:
    """El valor de un campo tal como se guarda. Una fecha va como AAAA-MM-DD (`ValueError` si
    no lo es); un texto, tal cual."""
    if tipo == "fecha":
        return date.fromisoformat(valor.strip()).isoformat()
    return valor


def bajo_el_aviso(cantidad: float | None, minimo: float | None) -> bool:
    """¿Lo que queda llegó al punto de aviso? Sin punto de aviso, el aviso es quedarse en cero.
    Una cosa que no lleva la cuenta nunca avisa por cantidad."""
    return cantidad is not None and cantidad <= (minimo or 0)


def duracion_estimada(compras: Sequence[datetime]) -> int | None:
    """Cuántos días suele durar, según el tiempo entre una compra y la siguiente (la mediana de
    los últimos intervalos). Hace falta haberla comprado al menos dos veces en días distintos."""
    fechas = sorted(compras)
    intervalos = [
        dias for a, b in pairwise(fechas) if (dias := (b - a).total_seconds() / 86400) >= 1
    ]
    if not intervalos:
        return None
    return max(1, round(median(intervalos[-INTERVALOS:])))


def evaluar(
    cosa: Mapping[str, Any], compras: Sequence[datetime], hoy: date, tz: tzinfo
) -> dict[str, Any]:
    """Lo que se deduce de una cosa: cuánto dura (`dura`, y si es `declarada` o `estimada`),
    cuándo se acabaría (`se_acaba`) y por qué toca comprarla (`motivo`, None si no toca).
    `cosa["comprar"]` dice si su estado actual pide comprar; `cosa["lleva_compras"]`, si su
    colección lleva compras (si no, nunca toca comprarla)."""
    declarada = cosa.get("dura_dias")
    dura = int(declarada) if declarada else duracion_estimada(compras)
    origen = "declarada" if declarada else "estimada" if dura else None
    repuesto: datetime | None = cosa.get("repuesto_at")
    se_acaba = repuesto.astimezone(tz).date() + timedelta(days=dura) if repuesto and dura else None
    motivo: str | None = None
    if not cosa.get("lleva_compras", True):
        pass  # su colección no lleva compras: nunca toca comprarla
    elif cosa["comprar"]:
        motivo = "estado"
    elif bajo_el_aviso(cosa.get("cantidad"), cosa.get("minimo")):
        motivo = "cantidad"
    elif se_acaba is not None and se_acaba <= hoy + timedelta(days=HORIZONTE_DIAS):
        pospuesto: date | None = cosa.get("posponer_hasta")
        if pospuesto is None or pospuesto <= hoy:
            motivo = "por_acabarse"
    return {"dura": dura, "dura_origen": origen, "se_acaba": se_acaba, "motivo": motivo}


def dias_de_espera(dura: int | None) -> int:
    """«Todavía hay»: cuántos días se deja de sugerir algo que por duración ya debía acabarse."""
    return max(2, round((dura or 0) / 4))


def orden_de_compra(cosa: Mapping[str, Any]) -> tuple[int, int, str, str]:
    """Primero lo que su estado pide comprar (los estados más avanzados de la colección antes),
    después lo que bajó al punto de aviso, después lo que está por acabarse (lo más próximo
    antes); dentro de cada grupo, por nombre."""
    motivo = cosa.get("motivo") or ""
    se_acaba = cosa.get("se_acaba")
    return (
        _ORDEN.get(motivo, 9),
        -int(cosa.get("estado_orden") or 0) if motivo == "estado" else 0,
        se_acaba.isoformat() if motivo == "por_acabarse" and se_acaba else "",
        clave(str(cosa.get("nombre", ""))),
    )
