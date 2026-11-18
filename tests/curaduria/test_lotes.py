"""Lotes del curador: racimos enteros juntos, decisiones por par y enlaces que faltan."""

from __future__ import annotations

import pytest

from memex.curaduria.lotes import armar_lotes, decidir_pares, enlaces_faltantes, racimos
from memex.curaduria.motor import parse_grupos


def test_racimos_son_las_componentes_del_grafo() -> None:
    assert racimos([(1, 2), (2, 3), (7, 9)]) == [[1, 2, 3], [7, 9]]


def test_un_lote_junta_racimos_enteros_sin_partirlos() -> None:
    pares = [(1, 2), (2, 3), (10, 11), (20, 21), (21, 22), (22, 23)]
    lotes = armar_lotes(pares, max_fichas=5)
    assert [lo.fichas for lo in lotes] == [[1, 2, 3, 10, 11], [20, 21, 22, 23]]
    assert lotes[0].pares == [(1, 2), (2, 3), (10, 11)]


def test_un_racimo_enorme_va_en_tramos() -> None:
    pares = [(i, i + 1) for i in range(1, 12)]  # 12 fichas encadenadas
    lotes = armar_lotes(pares, max_fichas=5)
    assert [len(lo.fichas) for lo in lotes] == [5, 5, 2]


def test_decidir_pares_y_enlaces_faltantes() -> None:
    pares = [(1, 2), (2, 3)]
    grupos = [[1, 3]]  # el 2 quedó aparte: 1 y 3 son lo mismo, pero ningún par los une
    assert decidir_pares(pares, grupos) == {(1, 2): False, (2, 3): False}
    assert enlaces_faltantes(pares, grupos) == [(1, 3)]
    assert enlaces_faltantes(pares, [[1, 2, 3]]) == []


@pytest.mark.parametrize(
    ("content", "esperado"),
    [
        ('{"grupos": [{"ids": [1, 2, 99], "motivo": "x", "confianza": 0.9}]}', [(1, 2)]),
        ('```json\n{"grupos": [{"ids": [1], "motivo": "solo"}]}\n```', []),
        ('{"grupos": [{"ids": [1, 2]}, {"ids": [2, 3]}]}', [(1, 2)]),  # un id en un solo grupo
        ("no es json", []),
    ],
)
def test_parse_grupos_sanea(content: str, esperado: list[tuple[int, ...]]) -> None:
    assert [g.ids for g in parse_grupos(content, {1, 2, 3})] == esperado
