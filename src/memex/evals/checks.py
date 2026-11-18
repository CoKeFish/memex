"""Verificación PURA de un caso: lo que el sistema sacó contra lo que debía sacar.

Lo esperado (`expect`) es un JSON chico, pensado para escribirse a mano al registrar un error:

    {"max": 0}                                    # no debía sacar nada
    {"min": 1}                                    # debía sacar al menos una cosa
    {"some": [{"title": "publicar.*lista"}]}      # debe haber un item así
    {"none": [{"title": "identidad visual"}]}     # no debe haber ninguno así
    {"verdict": "relevant"}                       # (gate) el veredicto esperado

`some` y `none` son listas de PATRONES; un patrón es `{campo: regex, ...}` y un item lo cumple si
TODOS sus campos coinciden. El campo `*` busca en el item entero. Las regex ignoran mayúsculas y
tildes: quien registra el caso escribe «verificacion» y encuentra «Verificación».

No se compara texto exacto a propósito: el modelo redacta distinto cada vez («Enviar el informe»
/ «Mandar informe»). Lo que se fija es lo que importa —que exista, que no exista, de quién es, qué
fecha lleva— y eso sí es estable.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

#: Claves que entiende `expect`. Una clave desconocida es un error del caso, no un «pasa».
EXPECT_KEYS = frozenset({"min", "max", "some", "none", "verdict"})
#: Campo comodín de un patrón: el item completo, serializado.
ANY_FIELD = "*"


class ExpectError(ValueError):
    """El `expect` del caso está mal escrito (clave desconocida, regex inválida, tipo errado)."""


@dataclass(frozen=True)
class CheckResult:
    passed: bool
    #: Por qué no pasó, en palabras; vacío si pasó.
    reasons: list[str] = field(default_factory=list)


def _fold(text: str) -> str:
    """Minúsculas y sin tildes, para que la regex del caso no dependa de cómo acentuó el modelo."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _compile(pattern: str) -> re.Pattern[str]:
    try:
        return re.compile(_fold(pattern))
    except re.error as e:
        raise ExpectError(f"regex inválida {pattern!r}: {e}") from e


def _matches(item: Mapping[str, Any], pattern: Mapping[str, Any]) -> bool:
    """¿El item cumple TODOS los campos del patrón?"""
    for key, regex in pattern.items():
        haystack = _as_text(item) if key == ANY_FIELD else _as_text(item.get(key))
        if not _compile(str(regex)).search(_fold(haystack)):
            return False
    return True


def _patterns(expect: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    raw = expect.get(key, [])
    if isinstance(raw, Mapping):  # un solo patrón sin la lista: se acepta
        raw = [raw]
    if not isinstance(raw, list) or not all(isinstance(p, Mapping) and p for p in raw):
        raise ExpectError(f"`{key}` debe ser una lista de patrones {{campo: regex}} no vacíos")
    return list(raw)


def validate_expect(expect: Mapping[str, Any]) -> None:
    """Revisa el `expect` al registrar el caso: mejor fallar ahí que dar un «pasa» falso."""
    if not expect:
        raise ExpectError("`expect` vacío: el caso no verificaría nada")
    unknown = sorted(set(expect) - EXPECT_KEYS)
    if unknown:
        raise ExpectError(f"claves desconocidas {unknown}; válidas: {sorted(EXPECT_KEYS)}")
    for key in ("min", "max"):
        if key in expect and (not isinstance(expect[key], int) or expect[key] < 0):
            raise ExpectError(f"`{key}` debe ser un entero >= 0")
    for key in ("some", "none"):
        for pattern in _patterns(expect, key):
            for regex in pattern.values():
                _compile(str(regex))
    if "verdict" in expect and not isinstance(expect["verdict"], str):
        raise ExpectError("`verdict` debe ser texto")


def label_of(item: Mapping[str, Any]) -> str:
    """Una línea que identifica el item al leer un fallo: lo primero que tenga nombre."""
    for key in ("title", "name", "mentioned_name", "asunto", "counterparty", "description"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:80]
    return _as_text(item)[:80]


def evaluate(items: Sequence[Mapping[str, Any]], expect: Mapping[str, Any]) -> CheckResult:
    """Lo que salió (`items`) contra lo esperado. Para el gate, `items` es `[{"verdict": ...}]`."""
    validate_expect(expect)
    reasons: list[str] = []
    labels = [label_of(i) for i in items]

    if "max" in expect and len(items) > expect["max"]:
        tope = "nada" if expect["max"] == 0 else f"a lo sumo {expect['max']}"
        reasons.append(f"debía sacar {tope} y sacó {len(items)}: {labels}")
    if "min" in expect and len(items) < expect["min"]:
        reasons.append(f"debía sacar al menos {expect['min']} y sacó {len(items)}: {labels}")
    for pattern in _patterns(expect, "some"):
        if not any(_matches(i, pattern) for i in items):
            reasons.append(f"falta un item con {dict(pattern)}; salió: {labels}")
    for pattern in _patterns(expect, "none"):
        hits = [label_of(i) for i in items if _matches(i, pattern)]
        if hits:
            reasons.append(f"no debía haber un item con {dict(pattern)}; salió: {hits}")
    if "verdict" in expect:
        got = [str(i.get("verdict")) for i in items]
        wrong = [g for g in got if g != expect["verdict"]]
        if wrong or not got:
            reasons.append(f"veredicto esperado {expect['verdict']!r}; salió {got or 'ninguno'}")
    return CheckResult(passed=not reasons, reasons=reasons)
