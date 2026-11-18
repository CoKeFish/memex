"""Los tests de «¿llego a tiempo?» se escribieron con el aviso 30 min antes de salir y sin espera
del carro: los defaults cambiaron (aviso cerca de la hora de salir, 15 min hasta que llega el
carro), así que acá se fijan los de antes para que sigan midiendo lo mismo."""

from __future__ import annotations

from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _transporte_como_antes(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("MEMEX_TRANSPORT_PICKUP_MIN", "0")
    monkeypatch.setenv("MEMEX_TRANSPORT_LEAD_MIN", "30")
    yield


@pytest.fixture(autouse=True)
def _sin_memoria_de_viajes() -> Iterator[None]:
    """Lo que el job ya calculó vive en memoria del proceso: cada test arranca sin nada."""
    from memex.transport.service import _MEMORIA

    _MEMORIA.clear()
    yield
    _MEMORIA.clear()
