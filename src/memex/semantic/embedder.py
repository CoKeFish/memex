"""Quién calcula los vectores.

- `LocalEmbedder`: fastembed (ONNX en CPU), modelo multilingüe chico. Carga perezosa y una sola vez
  por proceso; sin red en runtime (el modelo se hornea en la imagen, `FASTEMBED_CACHE_PATH`).
  Medido en el PC del dueño: ~1,4 ms por título; carga ~8 s la primera vez.
- `FixedEmbedder`: doble para tests: vectores dados por texto (o por prefijo), sin modelo.
- `get_embedder()`: el del BLOQUEO (títulos cortos, modelo chico); `get_ficha_embedder()`: el de
  las FICHAS de mensaje (modelo grande, `settings.ficha_model`). Ambos obedecen a
  `settings.semantic_provider` (`local` | `off`): `off` apaga todo sin tocar código. Los tests
  inyectan uno con `use_embedder` (vale para los dos).
"""

from __future__ import annotations

import math
import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Protocol

from memex.config import settings
from memex.logging import get_logger

_log = get_logger("memex.semantic.embedder")


class Embedder(Protocol):
    #: Nombre estable del modelo: llave de los vectores guardados (cambiar de modelo = re-embeber).
    model: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def normalize(vec: Sequence[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in vec))
    return [x / n for x in vec] if n > 0 else [0.0 for _ in vec]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Coseno de dos vectores YA normalizados (los guardados lo están)."""
    return float(sum(x * y for x, y in zip(a, b, strict=False)))


class FixedEmbedder:
    """Doble de test: `vectors` mapea texto (normalizado a minúsculas) → vector. Un texto sin
    vector recibe uno determinista y ortogonal a todo lo demás (no se parece a nada)."""

    model = "fixed-test"

    def __init__(self, vectors: Mapping[str, Sequence[float]] | None = None, dim: int = 8) -> None:
        self.vectors = {k.lower().strip(): normalize(v) for k, v in (vectors or {}).items()}
        self.dim = dim
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        out: list[list[float]] = []
        for t in texts:
            key = t.lower().strip()
            vec = self.vectors.get(key)
            if vec is None:
                # ortogonal determinista: un 1 en una posición derivada del texto
                dim = max(self.dim, max((len(v) for v in self.vectors.values()), default=0))
                vec = [0.0] * dim
                vec[hash(key) % dim] = 1.0
            out.append(list(vec))
        return out


class LocalEmbedder:
    """fastembed (ONNX, CPU). Carga perezosa y compartida por proceso."""

    #: Lotes chicos: el modelo de fichas es grande y con 64 textos a la vez la memoria pico del
    #: contenedor se dispara (medido 2026-10-02: el proceso murió por memoria con textos largos).
    batch_size = 16

    def __init__(self, model: str) -> None:
        self.model = model
        self._impl: object | None = None
        self._lock = threading.Lock()

    def _load(self) -> object:
        if self._impl is None:
            with self._lock:
                if self._impl is None:
                    from fastembed import TextEmbedding

                    _log.info("semantic.model.loading", model=self.model)
                    self._impl = TextEmbedding(model_name=self.model)
                    _log.info("semantic.model.loaded", model=self.model)
        return self._impl

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        impl = self._load()
        vecs = impl.embed(list(texts), batch_size=self.batch_size)  # type: ignore[attr-defined]
        return [normalize([float(x) for x in v]) for v in vecs]


#: Los dos embedders del proceso, por nombre: `bloqueo` (títulos cortos, modelo chico) y `fichas`
#: (fichas de mensaje, modelo grande). Cada uno carga una sola vez.
_current: dict[str, Embedder] = {}
_override: Embedder | None = None
#: `use_embedder(None)` significa APAGADO durante el bloque (no «sin override»).
_override_set = False
_lock = threading.Lock()


def _embedder_for(kind: str, model: str) -> Embedder | None:
    if _override_set:
        return _override
    provider = settings.semantic_provider.strip().lower()
    if provider in ("", "off", "none", "0", "false"):
        return None
    emb = _current.get(kind)
    if emb is None:
        with _lock:
            emb = _current.get(kind)
            if emb is None:
                try:
                    import fastembed  # noqa: F401
                except ImportError:
                    _log.warning("semantic.provider.unavailable", provider=provider)
                    return None
                emb = LocalEmbedder(model)
                _current[kind] = emb
    return emb


def get_embedder() -> Embedder | None:
    """El embedder del BLOQUEO (títulos y nombres cortos), o None si el bloqueo semántico está
    apagado (`semantic_provider=off`) o el proveedor no está disponible (falta la dependencia):
    el resto del sistema sigue sin él."""
    return _embedder_for("bloqueo", settings.semantic_model)


def get_ficha_embedder() -> Embedder | None:
    """El embedder de las FICHAS de mensaje (`settings.ficha_model`). Misma perilla de apagado que
    el bloqueo; los tests lo fijan con el mismo `use_embedder`."""
    return _embedder_for("fichas", settings.ficha_model)


@contextmanager
def use_embedder(embedder: Embedder | None) -> Iterator[None]:
    """Tests: fija el embedder (o None = apagado) durante el bloque."""
    global _override, _override_set
    prev, prev_set = _override, _override_set
    _override, _override_set = embedder, True
    try:
        yield
    finally:
        _override, _override_set = prev, prev_set
