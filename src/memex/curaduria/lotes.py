"""Cómo se arman los lotes (puro, sin DB): las fichas que comparten sospechas van juntas.

Los pares sospechosos de la FASE 1 forman un grafo; cada componente conexa es un «racimo» de
copias posibles de lo mismo (las seis versiones del vuelo, los cuatro avisos del hackatón). Un
lote junta racimos enteros —nunca parte uno salvo que sea enorme— hasta `max_fichas`, para que el
curador vea a la vez todo lo que podría ser lo mismo.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

#: Fichas por lote: suficiente para un racimo grande (un viaje entero) sin ahogar al modelo.
MAX_FICHAS = 30


@dataclass
class Lote:
    fichas: list[int] = field(default_factory=list)
    pares: list[tuple[int, int]] = field(default_factory=list)


def racimos(pares: Iterable[tuple[int, int]]) -> list[list[int]]:
    """Componentes conexas del grafo de sospechas, cada una ordenada; en orden por su menor id."""
    padre: dict[int, int] = {}

    def raiz(x: int) -> int:
        padre.setdefault(x, x)
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    for a, b in pares:
        ra, rb = raiz(a), raiz(b)
        if ra != rb:
            padre[max(ra, rb)] = min(ra, rb)
    grupos: dict[int, list[int]] = {}
    for x in list(padre):
        grupos.setdefault(raiz(x), []).append(x)
    return sorted((sorted(g) for g in grupos.values()), key=lambda g: g[0])


def armar_lotes(pares: Sequence[tuple[int, int]], *, max_fichas: int = MAX_FICHAS) -> list[Lote]:
    """Junta racimos enteros en lotes de hasta `max_fichas` fichas. Un racimo más grande que eso
    va solo y se corta en tramos (sus pares entre tramos quedan para la próxima corrida)."""
    lotes: list[Lote] = []
    actual = Lote()
    for racimo in racimos(pares):
        tramos = (
            [racimo]
            if len(racimo) <= max_fichas
            else [racimo[i : i + max_fichas] for i in range(0, len(racimo), max_fichas)]
        )
        for tramo in tramos:
            if actual.fichas and len(actual.fichas) + len(tramo) > max_fichas:
                lotes.append(actual)
                actual = Lote()
            actual.fichas.extend(tramo)
    if actual.fichas:
        lotes.append(actual)
    for lote in lotes:
        dentro = set(lote.fichas)
        lote.pares = [(a, b) for a, b in pares if a in dentro and b in dentro]
    return lotes


def decidir_pares(
    pares: Sequence[tuple[int, int]], grupos: Sequence[Sequence[int]]
) -> dict[tuple[int, int], bool]:
    """Cada par del lote: ¿quedaron sus dos fichas en el mismo grupo del curador?"""
    grupo_de: dict[int, int] = {}
    for i, g in enumerate(grupos):
        for x in g:
            grupo_de[x] = i
    return {(a, b): (a in grupo_de and grupo_de.get(a) == grupo_de.get(b)) for a, b in pares}


def enlaces_faltantes(
    pares: Sequence[tuple[int, int]], grupos: Sequence[Sequence[int]]
) -> list[tuple[int, int]]:
    """Las uniones que el curador decidió y que ningún par sospechoso conecta (un grupo {1, 3}
    cuyos pares eran 1-2 y 2-3, con el 2 aparte): se agregan como pares nuevos para que la
    consolidación los junte. Cada miembro se enlaza al menor del grupo."""
    conectados: dict[int, set[int]] = {}
    for a, b in pares:
        conectados.setdefault(a, set()).add(b)
        conectados.setdefault(b, set()).add(a)
    out: list[tuple[int, int]] = []
    for g in grupos:
        miembros = sorted(set(g))
        if len(miembros) < 2:
            continue
        # ¿Los pares del grupo ya lo conectan entero?
        visto = {miembros[0]}
        pila = [miembros[0]]
        while pila:
            x = pila.pop()
            for y in conectados.get(x, ()):
                if y in miembros and y not in visto:
                    visto.add(y)
                    pila.append(y)
        out.extend((miembros[0], x) for x in miembros[1:] if x not in visto)
    return out
