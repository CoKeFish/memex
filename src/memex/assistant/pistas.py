"""Pistas de nombres mal escritos: lo que el usuario dictó contra los nombres que memex conoce.

Un dictado llega con los nombres propios cambiados (el transcriptor no los conoce) y quien escribe
de memoria los escribe parecido. El cerebro buscaba el nombre tal cual, no encontraba nada y dejaba
esa parte del pedido sin hacer (2026-11-13). Comparar palabras es trabajo de código, no del
modelo: acá se arma, sin LLM, la lista de «esto que dijo se parece a este nombre» y el cerebro la
recibe junto al mensaje. Son pistas, no reemplazos: el mensaje no se toca.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

#: Palabras de los nombres que no identifican a nadie: no se buscan parecidos a ellas.
_COMUNES = frozenset(
    {
        *("para", "como", "este", "esta", "estos", "estas", "todo", "toda", "todos", "todas"),
        *("pero", "donde", "desde", "hasta", "sobre", "entre", "tiene", "con", "sin", "por"),
        *("las", "los", "del", "una", "uno", "unos", "unas", "que", "mas", "sus"),
    }
)
_PALABRA = re.compile(r"[0-9a-zñ]+")
_ENTRE_COMILLAS = re.compile(r"«([^»]{2,120})»")
#: Tope de pistas por mensaje: más que esto es ruido para el modelo.
MAX_PISTAS = 12


def _norm(s: str) -> str:
    """Minúsculas y sin tildes (la ñ se conserva: distingue palabras)."""
    out = []
    for ch in unicodedata.normalize("NFD", s.lower().replace("ñ", "\0")):
        if unicodedata.category(ch) != "Mn":
            out.append(ch)
    return "".join(out).replace("\0", "ñ")


def _palabras(s: str) -> list[str]:
    return _PALABRA.findall(_norm(s))


def _distancia(a: str, b: str, tope: int) -> int:
    """Distancia de edición (Levenshtein), cortada apenas supera `tope`."""
    if abs(len(a) - len(b)) > tope:
        return tope + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > tope:
            return tope + 1
        prev = cur
    return prev[-1]


def _tope(dicha: str, real: str) -> int:
    """Cuántas letras pueden diferir: una en palabras cortas, dos en las largas."""
    return 1 if max(len(dicha), len(real)) <= 6 else 2


def _mismo_con_plural(a: str, b: str) -> bool:
    return a + "s" == b or b + "s" == a or a + "es" == b or b + "es" == a


def nombres_en(texto: str) -> list[str]:
    """Los nombres que un texto trae entre «comillas» (así lista la app lo que hay en pantalla)."""
    vistos: list[str] = []
    for m in _ENTRE_COMILLAS.finditer(texto):
        nombre = m.group(1).strip()
        if nombre not in vistos:
            vistos.append(nombre)
    return vistos


def pistas(mensaje: str, nombres: Sequence[str]) -> list[tuple[str, str]]:
    """(palabra dicha, nombre conocido al que se parece), en el orden del mensaje.

    Una palabra del mensaje da pista si NO es ya una palabra de algún nombre conocido y queda a
    una o dos letras de una que sí lo es. Las de tres letras solo contra siglas («SDF» ≈ «SEF»):
    entre palabras cortas comunes casi todo se parece."""
    vocabulario: dict[str, str] = {}  # palabra de un nombre → primer nombre que la trae
    siglas: set[str] = set()
    for nombre in nombres:
        for cruda in re.findall(r"[0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", nombre):
            w = _norm(cruda)
            # Solo lo que parece nombre propio (mayúscula inicial o sigla): contra las palabras
            # corrientes de un título («pagan», «viaje») cualquier verbo del mensaje se parece.
            if len(w) < 3 or w in _COMUNES or not cruda[0].isupper():
                continue
            vocabulario.setdefault(w, nombre)
            if cruda.isupper() and cruda.isalpha():
                siglas.add(w)
    out: list[tuple[str, str]] = []
    vistas: set[str] = set()
    for dicha in _palabras(mensaje):
        if len(dicha) < 3 or dicha in _COMUNES or dicha in vocabulario or dicha in vistas:
            continue
        vistas.add(dicha)
        mejor: tuple[int, str] | None = None
        for real, nombre in vocabulario.items():
            if _mismo_con_plural(dicha, real):
                mejor = None  # es la misma palabra: el modelo no necesita pista
                break
            corta = min(len(dicha), len(real)) <= 3
            if corta and (real not in siglas or len(dicha) != len(real)):
                continue
            tope = 1 if corta else _tope(dicha, real)
            d = _distancia(dicha, real, tope)
            if d <= tope and (mejor is None or d < mejor[0]):
                mejor = (d, nombre)
        if mejor is not None:
            out.append((dicha, mejor[1]))
            if len(out) >= MAX_PISTAS:
                break
    return out


def texto_pistas(mensaje: str, nombres: Sequence[str]) -> str:
    """El bloque que acompaña al mensaje, o «» si no hay pistas."""
    encontradas = pistas(mensaje, nombres)
    if not encontradas:
        return ""
    lista = "; ".join(f"«{dicha}» se parece a «{nombre}»" for dicha, nombre in encontradas)
    return (
        "[Posibles nombres mal escritos o mal transcritos en el mensaje: "
        f"{lista}. Son pistas calculadas por parecido de letras: usalas si encajan con lo que "
        "pide y decí qué nombre tomaste; ignoralas si no.]"
    )


def nombres_conocidos(user_id: int) -> list[str]:
    """Los nombres de los asuntos en curso: contra ellos se compara lo dictado cuando el mensaje
    no trae una pantalla (Telegram) o nombra algo que no está a la vista. Sin base, sin nombres."""
    try:
        from sqlalchemy import text

        from memex.db import connection

        with connection() as conn:
            rows = conn.execute(
                text(
                    "SELECT name FROM mod_asuntos WHERE user_id = :u AND merged_into_id IS NULL "
                    "AND status IN ('abierto', 'candidato') "
                    "ORDER BY last_signal_at DESC NULLS LAST "
                    "LIMIT 300"
                ),
                {"u": user_id},
            ).all()
    except Exception:
        return []
    return [str(r[0]) for r in rows if r[0]]


__all__ = ["MAX_PISTAS", "nombres_conocidos", "nombres_en", "pistas", "texto_pistas"]
