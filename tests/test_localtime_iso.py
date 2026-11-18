"""`local_iso`: el `ts` que ve el modelo va en hora local; «mañana» a las 19:42 de Bogotá no es el
día siguiente en UTC."""

from __future__ import annotations

from datetime import UTC, datetime

from memex.core.localtime import local_iso


def test_local_iso_convierte_a_la_zona_del_usuario() -> None:
    assert local_iso(datetime(2026, 9, 30, 0, 42, tzinfo=UTC)) == "2026-09-29T19:42:00-05:00"
    # sin zona se toma como UTC (como lo guarda la DB)
    assert local_iso(datetime(2026, 9, 30, 0, 42)) == "2026-09-29T19:42:00-05:00"
