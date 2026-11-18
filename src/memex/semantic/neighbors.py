"""Vecinos más cercanos entre TODO lo guardado de una clase: qué le llega junto al juez.

`store.neighbors` compara contra un ALCANCE que el llamador ya filtró (ids). Acá no hay filtro
previo: dado un vector (o un registro ya embebido), se traen los vectores de una clase (`slug`:
mensajes `inbox`, asuntos, identidades…) del MISMO modelo y se eligen los `k` más parecidos. Así
un juez no compara todo contra todo: compara cada cosa con sus vecinos, y una ficha de mensaje
puede buscar vecinos entre los asuntos aunque sean de otra clase (mismo modelo = mismo espacio).

El cálculo es una multiplicación de matriz en numpy sobre las filas de la clase (miles de filas de
1.024 dimensiones son milisegundos). Si una clase llega a decenas de miles, el siguiente paso es
pgvector; hasta ahí no hace falta. Determinista; sin vectores devuelve vacío.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.semantic.embedder import Embedder, get_ficha_embedder


@dataclass(frozen=True)
class Near:
    slug: str
    ref_id: int
    score: float


def vector_of(
    conn: Connection, user_id: int, slug: str, ref_id: int, *, model: str
) -> list[float] | None:
    row = conn.execute(
        text(
            "SELECT vec FROM semantic_vectors "
            "WHERE user_id = :u AND slug = :s AND ref_id = :r AND model = :m"
        ),
        {"u": user_id, "s": slug, "r": int(ref_id), "m": model},
    ).first()
    return [float(x) for x in row[0]] if row is not None and row[0] is not None else None


def nearest(
    conn: Connection,
    user_id: int,
    *,
    slug: str,
    query: Sequence[float],
    model: str,
    k: int,
    min_score: float = 0.0,
    exclude: Collection[int] = (),
    scope_ids: Collection[int] | None = None,
) -> list[Near]:
    """Los `k` registros de `slug` (del mismo `model`) más parecidos a `query`, de mayor a menor.
    `scope_ids` acota a esos ids (opcional); `exclude` saca ids (p. ej. el propio registro)."""
    if k <= 0 or not query:
        return []
    import numpy as np

    sql = (
        "SELECT ref_id, vec FROM semantic_vectors "
        "WHERE user_id = :u AND slug = :s AND model = :m AND dim = :d"
    )
    params: dict[str, object] = {"u": user_id, "s": slug, "m": model, "d": len(query)}
    if scope_ids is not None:
        sql += " AND ref_id = ANY(:ids)"
        params["ids"] = [int(i) for i in scope_ids]
    if exclude:
        sql += " AND NOT (ref_id = ANY(:ex))"
        params["ex"] = [int(i) for i in exclude]
    rows = conn.execute(text(sql), params).all()
    if not rows:
        return []
    ids = [int(r[0]) for r in rows]
    matrix = np.asarray([r[1] for r in rows], dtype=np.float32)
    scores = matrix @ np.asarray(query, dtype=np.float32)
    order = np.argsort(-scores, kind="stable")
    out: list[Near] = []
    for idx in order[: max(k, 0)]:
        score = round(float(scores[idx]), 4)
        if score < min_score:
            break
        out.append(Near(slug, ids[int(idx)], score))
    return out


def nearest_to(
    conn: Connection,
    user_id: int,
    *,
    slug_from: str,
    ref_id: int,
    slug_to: str,
    k: int,
    min_score: float = 0.0,
    embedder: Embedder | None = None,
) -> list[Near]:
    """Vecinos de un registro YA embebido (`slug_from`/`ref_id`) entre los de `slug_to`. El propio
    registro no compite cuando ambas clases son la misma. Sin vector guardado → vacío."""
    emb = embedder or get_ficha_embedder()
    if emb is None:
        return []
    q = vector_of(conn, user_id, slug_from, ref_id, model=emb.model)
    if q is None:
        return []
    exclude = (ref_id,) if slug_from == slug_to else ()
    return nearest(
        conn,
        user_id,
        slug=slug_to,
        query=q,
        model=emb.model,
        k=k,
        min_score=min_score,
        exclude=exclude,
    )


def nearest_to_text(
    conn: Connection,
    user_id: int,
    *,
    query: str,
    slug_to: str,
    k: int,
    min_score: float = 0.0,
    embedder: Embedder | None = None,
) -> list[Near]:
    """Vecinos de un texto suelto (una ficha recién armada, una consulta) entre los de `slug_to`."""
    emb = embedder or get_ficha_embedder()
    if emb is None or not query.strip():
        return []
    q = emb.embed([" ".join(query.split())])[0]
    return nearest(conn, user_id, slug=slug_to, query=q, model=emb.model, k=k, min_score=min_score)
