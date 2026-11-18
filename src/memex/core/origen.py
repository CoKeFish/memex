"""De dónde salió algo que se crea a mano: el asistente corre los comandos de memex en un proceso
aparte y le pasa el turno que los pidió en `MEMEX_ORIGEN` (`asistente:<id>`). Lo que se crea en
ese proceso (un evento, una tarea, un asunto) lo guarda en su `metadata.origen`, y la app puede
decir «lo pediste al asistente el 14 de octubre: …» en vez de mostrar algo sin rastro (diez
eventos aparecieron así el 2026-10-14 y nadie sabía de dónde venían).
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

ORIGEN_ENV = "MEMEX_ORIGEN"

#: El origen dentro de un mismo proceso (la API: «lo anotaste en la app»). Se copia a los hilos de
#: `asyncio.to_thread`.
_ORIGEN_CTX: ContextVar[str | None] = ContextVar("memex_origen", default=None)


@contextmanager
def origen_de(origen: str) -> Iterator[None]:
    tok = _ORIGEN_CTX.set(origen)
    try:
        yield
    finally:
        _ORIGEN_CTX.reset(tok)


def origen_actual() -> str | None:
    v = _ORIGEN_CTX.get() or os.environ.get(ORIGEN_ENV, "").strip()
    return v[:80] or None


def con_origen(metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """La metadata con el origen del proceso actual, si lo hay (no pisa uno explícito)."""
    out = dict(metadata or {})
    o = origen_actual()
    if o and "origen" not in out:
        out["origen"] = o
    return out
