"""Reproceso de extract con UN solo target: honra el gate de relevancia como el lote.

Regresión (auditoría 2026-10-01): el job automático llamaba `reprocess(stages=all, targets=[id])`
por cada correo que entraba solo; la vía per-mensaje (`extract_inbox`) salta el gate a propósito,
así que un correo recién juzgado «no relevante» igual se extraía (tareas con códigos de
verificación, eventos de invitaciones descartadas). Filtrar = no procesar."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.relevance.settings import upsert_settings
from memex.reprocess import reprocess


def _seed(source_id: int, verdict: str | None) -> int:
    with connection() as c:
        iid = c.execute(
            text(
                "INSERT INTO inbox (user_id, source_id, external_id, occurred_at, payload) "
                "VALUES (1, :sid, 'm1', :occ, CAST(:p AS JSONB)) RETURNING id"
            ),
            {
                "sid": source_id,
                "occ": datetime(2026, 9, 29, 12, 0, tzinfo=UTC),
                "p": json.dumps({"subject": "código", "body_text": "tu código es 123456"}),
            },
        ).scalar()
        c.execute(
            text(
                "INSERT INTO classifications (user_id, inbox_id, tier) VALUES (1, :i, 'individual')"
            ),
            {"i": iid},
        )
        if verdict:
            c.execute(
                text(
                    "INSERT INTO relevance_verdicts (user_id, inbox_id, verdict, method, reason) "
                    "VALUES (1, :i, :v, 'llm', 'x')"
                ),
                {"i": iid, "v": verdict},
            )
        c.execute(
            text(
                "INSERT INTO module_settings (user_id, module_slug, enabled) "
                "VALUES (1, 'tareas', TRUE) "
                "ON CONFLICT (user_id, module_slug) DO UPDATE SET enabled = TRUE"
            )
        )
        upsert_settings(c, 1, enabled=True)
    assert iid is not None
    return int(iid)


def _extractions() -> int:
    with connection() as c:
        return int(c.execute(text("SELECT count(*) FROM module_extractions")).scalar() or 0)


def test_un_solo_correo_no_relevante_no_se_extrae(seed_source: dict[str, Any]) -> None:
    iid = _seed(seed_source["id"], "not_relevant")
    out = asyncio.run(reprocess(1, stages=["extract"], targets=[iid]))
    assert out["results"]["extract"] == {
        "ok": 0,
        "errors": 0,
        "items": 0,
        "skipped": 1,
        "cost_usd": 0.0,
    }
    assert _extractions() == 0


def test_un_solo_correo_sin_veredicto_tampoco(seed_source: dict[str, Any]) -> None:
    """Pendiente de gate (el juez falló) → no se extrae; se reintenta cuando haya veredicto."""
    iid = _seed(seed_source["id"], None)
    out = asyncio.run(reprocess(1, stages=["extract"], targets=[iid]))
    assert out["results"]["extract"]["skipped"] == 1
    assert _extractions() == 0


def test_force_sobre_un_correo_filtrado_olvida_lo_extraido_y_no_reextrae(
    seed_source: dict[str, Any],
) -> None:
    """Limpieza de lo extraído cuando no debía: `--force` suelta el cursor y las filas de los
    módulos, y como el correo no pasa el gate, no se vuelve a extraer (sin LLM)."""
    iid = _seed(seed_source["id"], "not_relevant")
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO module_extractions (user_id, module_slug, inbox_id, item_count) "
                "VALUES (1, 'tareas', :i, 1)"
            ),
            {"i": iid},
        )
    assert _extractions() == 1
    out = asyncio.run(reprocess(1, stages=["extract"], targets=[iid], force=True))
    assert out["results"]["extract"]["skipped"] == 1
    assert _extractions() == 0


def _con_cursor(iid: int) -> None:
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO module_extractions (user_id, module_slug, inbox_id, item_count) "
                "VALUES (1, 'tareas', :i, 1)"
            ),
            {"i": iid},
        )


def test_force_sobre_un_correo_relevante_ya_extraido_lo_vuelve_a_leer(
    seed_source: dict[str, Any], monkeypatch: Any
) -> None:
    """Regresión del propio arreglo (2026-10-01): el filtro se preguntaba ANTES de olvidar, y el
    work-set solo trae lo que no tiene cursor → de un mensaje relevante ya extraído decía «no
    entra», y `--force` lo borraba sin releerlo (un recibo se quedó sin su transacción)."""
    iid = _seed(seed_source["id"], "relevant")
    _con_cursor(iid)
    llamadas: list[tuple[int, bool]] = []

    async def _fake_extract(
        user_id: int, inbox_id: int, *, scope: str, force: bool, modules: Any = None
    ) -> dict[str, Any]:
        # Cuando se llama, lo previo YA se olvidó (el cursor no está).
        llamadas.append((inbox_id, _extractions() == 0))
        return {"items": 2, "cost_usd": 0.001}

    monkeypatch.setattr("memex.reprocess.extract_inbox", _fake_extract)
    out = asyncio.run(reprocess(1, stages=["extract"], targets=[iid], force=True))
    assert llamadas == [(iid, True)]
    assert out["results"]["extract"] == {"ok": 1, "errors": 0, "items": 2, "cost_usd": 0.001}


def test_force_con_module_olvida_solo_ese_modulo(
    seed_source: dict[str, Any], monkeypatch: Any
) -> None:
    """`--module` acota el olvido y la re-lectura: el cursor del otro módulo sigue ahí cuando se
    llama a extraer, y a la extracción le llega el mismo filtro."""
    iid = _seed(seed_source["id"], "relevant")
    _con_cursor(iid)  # tareas
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO module_settings (user_id, module_slug, enabled) "
                "VALUES (1, 'finance', TRUE) "
                "ON CONFLICT (user_id, module_slug) DO UPDATE SET enabled = TRUE"
            )
        )
        c.execute(
            text(
                "INSERT INTO module_extractions (user_id, module_slug, inbox_id, item_count) "
                "VALUES (1, 'finance', :i, 1)"
            ),
            {"i": iid},
        )
    vistos: list[tuple[list[str], Any]] = []

    async def _fake_extract(
        user_id: int, inbox_id: int, *, scope: str, force: bool, modules: Any = None
    ) -> dict[str, Any]:
        with connection() as c:
            quedan = [
                str(r[0])
                for r in c.execute(text("SELECT module_slug FROM module_extractions ORDER BY 1"))
            ]
        vistos.append((quedan, modules))
        return {"items": 1, "cost_usd": 0.0}

    monkeypatch.setattr("memex.reprocess.extract_inbox", _fake_extract)
    out = asyncio.run(
        reprocess(1, stages=["extract"], targets=[iid], force=True, modules=["finance"])
    )
    assert vistos == [(["tareas"], frozenset({"finance"}))]
    assert out["modules"] == ["finance"]
    assert out["results"]["extract"]["ok"] == 1


def test_module_desconocido_es_error(seed_source: dict[str, Any]) -> None:
    iid = _seed(seed_source["id"], "relevant")
    with pytest.raises(ValueError, match="desconocido"):
        asyncio.run(reprocess(1, stages=["extract"], targets=[iid], modules=["no-existe"]))


def test_sin_force_un_correo_ya_extraido_no_se_toca(
    seed_source: dict[str, Any], monkeypatch: Any
) -> None:
    iid = _seed(seed_source["id"], "relevant")
    _con_cursor(iid)

    async def _no(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise AssertionError("ya está extraído: no se vuelve a leer sin --force")

    monkeypatch.setattr("memex.reprocess.extract_inbox", _no)
    out = asyncio.run(reprocess(1, stages=["extract"], targets=[iid]))
    assert out["results"]["extract"]["skipped"] == 1
    assert _extractions() == 1  # intacto
