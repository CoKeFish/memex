"""Itinerario: el minuto a minuto DENTRO de un evento («8:30 registro, 9:00 presentación»).

Una hackatón de tres días mandó su programa hora por hora en una imagen; guardar cada actividad
como evento llenaba la agenda de bloques de diez minutos, y no guardarlas perdía el programa. El
dueño (2026-10-21): «no son muchos eventos, sino eventos dentro de eventos». Cada evento (uno por
día) lleva sus pasos en `metadata.itinerario`; la app los muestra en un desplegable.

Un paso: `hora` (HH:MM o null), `fin` (opcional), `titulo` y `detalle`. Se guarda en el evento
crudo; el consolidado toma el del ganador o, si no tiene, el más largo de sus miembros.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import time
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

#: Tope de pasos por evento: un programa real cabe; más es el modelo listando de más.
MAX_PASOS = 30


class PasoItinerario(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    hora: time | None = None
    fin: time | None = None
    titulo: str
    detalle: str = ""

    @field_validator("hora", "fin", mode="before")
    @classmethod
    def _hora(cls, v: object) -> object:
        if v in ("", None):
            return None
        # «9:00» (como lo escribe la gente y a veces el modelo) → «09:00».
        if isinstance(v, str) and re.fullmatch(r"\d:\d{2}", v.strip()):
            return "0" + v.strip()
        return v

    @field_validator("titulo", "detalle", mode="before")
    @classmethod
    def _texto(cls, v: object) -> str:
        return " ".join(str(v or "").split())


def normalizar(raw: Any) -> list[dict[str, str | None]]:
    """Lo que venga (del modelo, de la DB, de la CLI) → lista de pasos JSON, ordenada por hora
    (sin hora al final, en su orden), sin pasos vacíos ni repetidos."""
    if not isinstance(raw, list | tuple):
        return []
    pasos: list[PasoItinerario] = []
    vistos: set[tuple[time | None, str]] = set()
    for item in raw:
        try:
            p = item if isinstance(item, PasoItinerario) else PasoItinerario.model_validate(item)
        except (ValueError, TypeError):
            continue
        clave = (p.hora, p.titulo.casefold())
        if not p.titulo or clave in vistos:
            continue
        vistos.add(clave)
        pasos.append(p)
    pasos.sort(key=lambda p: (p.hora is None, p.hora or time(0)))
    return [_json(p) for p in pasos[:MAX_PASOS]]


def _json(p: PasoItinerario) -> dict[str, str | None]:
    return {
        "hora": p.hora.strftime("%H:%M") if p.hora else None,
        "fin": p.fin.strftime("%H:%M") if p.fin else None,
        "titulo": p.titulo,
        "detalle": p.detalle,
    }


def elegir(miembros: Sequence[Mapping[str, Any]], winner_id: int | None) -> list[dict[str, Any]]:
    """El itinerario del evento consolidado: el del ganador si tiene; si no, el más largo."""
    por_id = {int(m["id"]): normalizar(m.get("itinerario")) for m in miembros}
    if winner_id is not None and por_id.get(int(winner_id)):
        return list(por_id[int(winner_id)])
    mejor: list[dict[str, str | None]] = []
    for pasos in por_id.values():
        if len(pasos) > len(mejor):
            mejor = pasos
    return list(mejor)


#: «HH:MM[-HH:MM] título»; el rango acepta guion o raya (U+2013, como lo escriben los programas).
_RAYA = chr(0x2013)
_PASO = re.compile(
    r"^\s*(?:(\d{1,2}:\d{2})(?:\s*[-" + _RAYA + r"]\s*(\d{1,2}:\d{2}))?\s+)?(.+?)\s*$"
)


def parse_paso(texto: str) -> dict[str, str | None]:
    """`"08:30 Registro"`, `"9:00-10:40 Mentorías | por grupo"` o `"Cierre"` → un paso."""
    titulo, _, detalle = texto.partition("|")
    m = _PASO.match(titulo)
    if m is None or not m.group(3).strip():
        raise ValueError(f"paso vacío: {texto!r}")
    paso = PasoItinerario(hora=m.group(1), fin=m.group(2), titulo=m.group(3), detalle=detalle)
    return _json(paso)


def como_texto(pasos: Iterable[Mapping[str, Any]]) -> str:
    """Una línea por paso, para la descripción del evento en Google Calendar."""
    lineas = []
    for p in pasos:
        hora = p.get("hora") or ""
        if hora and p.get("fin"):
            hora = f"{hora}-{p['fin']}"
        linea = f"{hora} {p.get('titulo', '')}".strip()
        if p.get("detalle"):
            linea += f" — {p['detalle']}"
        lineas.append(linea)
    return "\n".join(lineas)
