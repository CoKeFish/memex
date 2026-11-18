"""Tercera fuente de candidatos de merge de identidades: vecinos por significado.

Las dos primeras son léxicas (trigramas del nombre y contención de tokens, `fuzzy`). Esta embebe
la FICHA de la identidad (nombre, tipo, alias, dominios y handles, notas) con el modelo de fichas
(`memex.semantic`) y propone como candidato al vecino más cercano. Solo para ORGANIZACIONES y
PRODUCTOS: el nombre de una persona casi no dice nada por significado («Juan Pérez» se parece a
cualquier «Juan»), y el sesgo del directorio es a coexistir.

Alcance: misma clase y MISMO PADRE (o ambas sin padre). Medido 2026-10-02 sobre las 294
organizaciones y productos del dueño: dos «Biblioteca Central» con padres distintos (la de la
universidad y la del instituto de idiomas) dan 1,00 y NO son la misma; «Biblioteca Central» y
«Biblioteca Mayor», hijas del mismo padre, 0,84 y sí lo son. Sin el padre como alcance, la
mitad de los pares por encima de 0,78 era ruido («Notion»/«Unity», «Zema»/«Sezma»); el piso
queda alto (0,80) y solo entra el primer vecino. Nunca funde solo: encola para el juez
(`dedup_llm`, sesgo a coexistir).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.logging import get_logger
from memex.semantic.embedder import Embedder, get_ficha_embedder
from memex.semantic.neighbors import nearest
from memex.semantic.store import upsert_vectors

_log = get_logger("memex.modules.identidades.vecinos")

SLUG_IDENTIDADES = "identidades"
#: Clases donde el significado del nombre dice algo.
KINDS: tuple[str, ...] = ("organizacion", "producto")
#: Piso de coseno (modelo de fichas) y cuántos vecinos se proponen por identidad.
MIN_SCORE = 0.80
TOP_K = 1
REASON = "semantic"

_LABEL = {"organizacion": "organización", "producto": "producto", "persona": "persona"}


@dataclass(frozen=True)
class IdentityFicha:
    id: int
    kind: str
    parent_id: int | None
    display_name: str
    aliases: tuple[str, ...]
    identifiers: str
    notes: str

    def text(self) -> str:
        parts = [f"Nombre: {self.display_name}", f"Tipo: {_LABEL.get(self.kind, self.kind)}"]
        if self.aliases:
            parts.append("Alias: " + ", ".join(self.aliases[:4]))
        if self.identifiers:
            parts.append("Identificadores: " + self.identifiers[:120])
        if self.notes:
            parts.append("Notas: " + " ".join(self.notes.split())[:160])
        return ". ".join(parts)


_SQL = """
SELECT i.id, i.kind, i.parent_identity_id, i.display_name,
       coalesce(i.aliases, ARRAY[]::text[]), coalesce(i.notes, ''),
       coalesce((SELECT string_agg(x.value, ', ' ORDER BY x.kind, x.value)
                 FROM mod_identidades_identifiers x
                 WHERE x.identity_id = i.id AND x.kind IN ('domain', 'handle')), '')
FROM mod_identidades i
WHERE i.user_id = :u {where}
ORDER BY i.id
"""


def load_fichas(
    conn: Connection,
    user_id: int,
    *,
    ids: Sequence[int] | None = None,
    kinds: Sequence[str] = KINDS,
) -> list[IdentityFicha]:
    where = "AND i.kind = ANY(:kinds)"
    params: dict[str, object] = {"u": user_id, "kinds": list(kinds)}
    if ids is not None:
        where += " AND i.id = ANY(:ids)"
        params["ids"] = [int(i) for i in ids]
    rows = conn.execute(text(_SQL.format(where=where)), params).all()
    return [
        IdentityFicha(
            int(r[0]),
            str(r[1]),
            int(r[2]) if r[2] is not None else None,
            str(r[3]),
            tuple(str(a) for a in (r[4] or [])),
            str(r[6] or ""),
            str(r[5] or ""),
        )
        for r in rows
    ]


def refresh_vectors(
    conn: Connection,
    user_id: int,
    fichas: Sequence[IdentityFicha],
    *,
    embedder: Embedder | None = None,
) -> int:
    emb = embedder or get_ficha_embedder()
    if emb is None or not fichas:
        return 0
    return upsert_vectors(
        conn, user_id, SLUG_IDENTIDADES, [(f.id, f.text()) for f in fichas], embedder=emb
    )


def _scope_ids(conn: Connection, user_id: int, f: IdentityFicha) -> list[int]:
    """Las identidades contra las que compite: misma clase, mismo padre (o ambas sin padre)."""
    return [
        int(r[0])
        for r in conn.execute(
            text(
                "SELECT id FROM mod_identidades WHERE user_id = :u AND kind = :k AND id <> :i "
                "AND parent_identity_id IS NOT DISTINCT FROM :p"
            ),
            {"u": user_id, "k": f.kind, "i": f.id, "p": f.parent_id},
        ).all()
    ]


def semantic_candidates(
    conn: Connection,
    user_id: int,
    identity_id: int,
    *,
    embedder: Embedder | None = None,
    min_score: float = MIN_SCORE,
    k: int = TOP_K,
) -> list[tuple[int, float]]:
    """Vecinos por significado de UNA identidad (organización o producto) dentro de su alcance:
    `[(otra_id, coseno)]`. Embebe (y guarda) su ficha; sin embedder o fuera de `KINDS`, vacío."""
    emb = embedder or get_ficha_embedder()
    if emb is None:
        return []
    fichas = load_fichas(conn, user_id, ids=[identity_id])
    if not fichas:
        return []
    me = fichas[0]
    scope = _scope_ids(conn, user_id, me)
    if not scope:
        return []
    refresh_vectors(conn, user_id, [me, *load_fichas(conn, user_id, ids=scope)], embedder=emb)
    q = emb.embed([me.text()])[0]
    found = nearest(
        conn,
        user_id,
        slug=SLUG_IDENTIDADES,
        query=q,
        model=emb.model,
        k=k,
        min_score=min_score,
        exclude=[me.id],
        scope_ids=scope,
    )
    return [(n.ref_id, n.score) for n in found]


def propose_for(conn: Connection, user_id: int, identity_id: int) -> int:
    """Encola como candidatos de merge (para el juez) los vecinos por significado de una
    identidad recién creada. Devuelve cuántos encoló. Best-effort."""
    from memex.modules.identidades.module import _propose_merge_candidate

    try:
        found = semantic_candidates(conn, user_id, identity_id)
    except Exception as exc:  # pragma: no cover - defensivo: nunca frena la extracción
        _log.warning("identidades.vecinos.failed", identity_id=identity_id, error=str(exc)[:200])
        return 0
    for other, score in found:
        _propose_merge_candidate(conn, user_id, identity_id, other, REASON, score)
        _log.info(
            "identidades.vecinos.candidate", identity_id=identity_id, other=other, score=score
        )
    return len(found)


def sweep(conn: Connection, user_id: int, *, kinds: Sequence[str] = KINDS) -> dict[str, int]:
    """Barrido del directorio: para cada organización/producto, su vecino por significado dentro
    de su alcance → candidato para el juez. Idempotente (el par ya encolado no se repite)."""
    from memex.modules.identidades.module import _propose_merge_candidate

    emb = get_ficha_embedder()
    if emb is None:
        return {"identidades": 0, "pares": 0}
    fichas = load_fichas(conn, user_id, kinds=kinds)
    refresh_vectors(conn, user_id, fichas, embedder=emb)
    by_id = {f.id: f for f in fichas}
    pairs: set[tuple[int, int]] = set()
    for f in fichas:
        scope = [
            o.id for o in fichas if o.id != f.id and o.kind == f.kind and o.parent_id == f.parent_id
        ]
        if not scope:
            continue
        q = emb.embed([f.text()])[0]
        for n in nearest(
            conn,
            user_id,
            slug=SLUG_IDENTIDADES,
            query=q,
            model=emb.model,
            k=TOP_K,
            min_score=MIN_SCORE,
            exclude=[f.id],
            scope_ids=scope,
        ):
            key = (min(f.id, n.ref_id), max(f.id, n.ref_id))
            if key not in pairs:
                pairs.add(key)
                _propose_merge_candidate(conn, user_id, key[0], key[1], REASON, n.score)
                _log.info(
                    "identidades.vecinos.candidate",
                    identity_id=key[0],
                    other=key[1],
                    score=n.score,
                    names=[by_id[key[0]].display_name[:40], by_id[key[1]].display_name[:40]],
                )
    return {"identidades": len(fichas), "pares": len(pairs)}
