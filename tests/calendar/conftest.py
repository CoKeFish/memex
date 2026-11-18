"""Fixtures de los tests de calendario."""

from __future__ import annotations

from datetime import date

import pytest

from memex.modules.calendar import consolidate


@pytest.fixture
def conflicts_as_of_june(monkeypatch: pytest.MonkeyPatch) -> None:
    """Los choques solo se encolan para lo que todavía no pasó. Los tests que arman un choque con
    fechas fijas de junio de 2026 corren «como si fuera» el 1 de junio."""
    monkeypatch.setattr(consolidate, "_today", lambda: date(2026, 6, 1))


@pytest.fixture
def conflicts_as_of_september(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ídem para los que usan fechas fijas de mediados de septiembre de 2026."""
    monkeypatch.setattr(consolidate, "_today", lambda: date(2026, 9, 10))
