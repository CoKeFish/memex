"""Qué asuntos ve el asignador: los VECINOS de cada mensaje del lote, no el catálogo entero.

Hasta el 2026-10-02 cada lote iba al modelo con todos los asuntos vigentes: crece con cada asunto
nuevo («todo contra todo») y, con un catálogo largo, el modelo a veces abría un asunto que ya
existía con otro nombre. Ahora, para cada mensaje del lote, su vector (la ficha que dejó la
extracción; si aún no la tiene, el texto crudo embebido al vuelo con el mismo modelo) busca:

- los `k` asuntos más parecidos (los asuntos se embeben con el modelo de fichas, ficha-like:
  nombre, tipo, alias/entidades, descripción), y
- los asuntos de sus `k` mensajes más parecidos ya asignados (lo parecido-pero-escrito-distinto
  llega por esta vía: el mensaje gemelo ya sabe a qué asunto va).

La unión sobre el lote (más los asuntos ya adheridos por llave) es el catálogo del prompt. El
modelo sigue decidiendo «¿es uno de estos o es nuevo?»; esto solo decide qué le llega junto.

Medido en sombra sobre 409 correos ya asignados (vectores del texto crudo, sin ficha, es decir el
peor caso): con k=3 el asunto correcto estaba entre los candidatos el 100 % de las veces y un lote
de 10 mensajes veía la mitad del catálogo (36 de 86). Sin embedder, o con `k=0`, se vuelve al
catálogo entero: nada se pierde, solo se gasta más.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.logging import get_logger
from memex.modules.asuntos import store
from memex.modules.asuntos.adhesion import MessageView
from memex.semantic.embedder import Embedder, get_ficha_embedder
from memex.semantic.fichas import SLUG_INBOX
from memex.semantic.neighbors import nearest, vector_of
from memex.semantic.store import upsert_vectors

_log = get_logger("memex.modules.asuntos.candidatos")

#: Slug de los vectores de asuntos (compartido con `gemelos`, que usa el modelo chico; acá va el
#: modelo de fichas: la columna `model` los separa).
SLUG_ASUNTOS = "asuntos"
_URL = re.compile(r"[\[(<]?https?://\S+[\])>]?")
#: Cuánto texto crudo se embebe cuando el mensaje todavía no tiene ficha.
_RAW_BODY_CHARS = 400


def ficha_text(name: str, kind: str, claves: Sequence[str], description: str) -> str:
    """El molde de ficha de un asunto (el mismo que la ficha de los mensajes): nombre, tipo,
    claves y el comienzo de la descripción. Lo usan el catálogo y un asunto PROPUESTO (gemelos),
    así los dos caen en el mismo sitio del espacio."""
    desc = " ".join(description.split())[:200]
    parts = [f"Asunto: {name.strip()}"]
    if kind:
        parts.append(f"Tipo: {kind}")
    if claves:
        parts.append("Claves: " + ", ".join(c for c in claves if c))
    out = ". ".join(parts)
    return f"{out}. {desc}" if desc else out


def asunto_ficha_text(a: store.Asunto) -> str:
    """El asunto del catálogo rendido como ficha: alias y entidades como claves."""
    return ficha_text(a.name, a.kind, [*a.aliases[:3], *a.entities[:6]], a.description)


def refresh_asunto_vectors(
    conn: Connection, user_id: int, cat: Sequence[store.Asunto], *, embedder: Embedder | None = None
) -> int:
    """Vector de ficha de cada asunto del catálogo (salta los que no cambiaron)."""
    emb = embedder or get_ficha_embedder()
    if emb is None:
        return 0
    return upsert_vectors(
        conn, user_id, SLUG_ASUNTOS, [(a.id, asunto_ficha_text(a)) for a in cat], embedder=emb
    )


def raw_text(m: MessageView) -> str:
    body = " ".join(_URL.sub(" ", m.body or "").split())[:_RAW_BODY_CHARS]
    return f"{m.sender_label}: {m.subject}. {body}"


def message_vectors(
    conn: Connection, user_id: int, batch: Sequence[MessageView], *, embedder: Embedder
) -> dict[int, list[float]]:
    """El vector de cada mensaje: la ficha guardada si existe; si no, el texto crudo al vuelo."""
    out: dict[int, list[float]] = {}
    missing: list[MessageView] = []
    for m in batch:
        v = vector_of(conn, user_id, SLUG_INBOX, m.id, model=embedder.model)
        if v is None:
            missing.append(m)
        else:
            out[m.id] = v
    if missing:
        for m, v in zip(missing, embedder.embed([raw_text(m) for m in missing]), strict=True):
            out[m.id] = v
    return out


def _asuntos_of_messages(conn: Connection, user_id: int, inbox_ids: Sequence[int]) -> set[int]:
    if not inbox_ids:
        return set()
    return {
        int(x)
        for x in conn.execute(
            text(
                "SELECT asunto_id FROM mod_asuntos_evidence "
                "WHERE user_id = :u AND inbox_id = ANY(:ids) AND status = 'active'"
            ),
            {"u": user_id, "ids": [int(i) for i in inbox_ids]},
        ).scalars()
    }


def select_candidates(
    conn: Connection,
    user_id: int,
    cat: Sequence[store.Asunto],
    batch: Sequence[MessageView],
    *,
    k: int,
    embedder: Embedder | None = None,
) -> list[store.Asunto]:
    """Los asuntos del catálogo que le llegan al modelo para este lote (en el orden del catálogo).
    `k <= 0` o sin embedder → el catálogo entero."""
    emb = embedder or get_ficha_embedder()
    if k <= 0 or emb is None or not cat or not batch:
        return list(cat)
    refresh_asunto_vectors(conn, user_id, cat, embedder=emb)
    cat_ids = [a.id for a in cat]
    chosen: set[int] = {m.preassigned for m in batch if m.preassigned is not None}
    vecs = message_vectors(conn, user_id, batch, embedder=emb)
    by_message: dict[int, int] = {}
    for m in batch:
        v = vecs.get(m.id)
        if v is None:
            continue
        near_a = nearest(
            conn, user_id, slug=SLUG_ASUNTOS, query=v, model=emb.model, k=k, scope_ids=cat_ids
        )
        near_m = nearest(
            conn, user_id, slug=SLUG_INBOX, query=v, model=emb.model, k=k, exclude=[m.id]
        )
        found = {n.ref_id for n in near_a} | _asuntos_of_messages(
            conn, user_id, [n.ref_id for n in near_m]
        )
        by_message[m.id] = len(found)
        chosen |= found
    shown = [a for a in cat if a.id in chosen]
    _log.info(
        "asuntos.candidatos",
        user_id=user_id,
        k=k,
        batch=len(batch),
        catalog=len(cat),
        shown=len(shown),
        per_message=by_message,
    )
    return shown
