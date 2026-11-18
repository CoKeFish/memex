"""La FICHA de un mensaje: de qué asunto es, dicho en pocas palabras, para agruparlo con otros.

Sale de la MISMA llamada de extracción (sin llamada extra): el modelo que ya lee el lote devuelve,
además de los items de cada módulo, una ficha por mensaje con el nombre estable del asunto, la
organización, la clase de mensaje y palabras clave. Esa ficha —no el texto crudo— es lo que se
embebe (`semantic_vectors`, slug `inbox`, modelo de `settings.ficha_model`) y lo que los jueces
consultan para saber QUÉ comparar con qué (vecinos) antes de decidir. Los números, fechas y
negaciones no viven acá: los compara el juez con operaciones exactas.

Medido (2026-10-02, conjunto de 436 correos reales en 60 asuntos elegidos a mano, sin mirar cómo
los había agrupado memex): con el texto crudo el modelo chico incluye entre sus 10 vecinos el 85 %
de los correos relacionados; con la ficha, el 89 %, y deja pasar la mitad de intrusos. El resumen
en prosa no ayuda; la ficha de palabras clave sí, con todos los modelos probados.

La ficha es por mensaje; una ráfaga de chat comparte la suya. Si un mensaje llega por dos llamadas
(dos unidades de extracción), vale la primera ficha que se guardó: `forget_fichas` las suelta al
re-extraer con `force`.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.logging import get_logger
from memex.semantic.embedder import Embedder, get_ficha_embedder
from memex.semantic.store import delete_vectors, upsert_vectors
from memex.version import code_version

_log = get_logger("memex.semantic.fichas")

#: Slug de los vectores de mensajes en `semantic_vectors` (`ref_id` = inbox.id).
SLUG_INBOX = "inbox"

_MAX_ASUNTO = 160
_MAX_ORG = 120
_MAX_TIPO = 60
_MAX_CLAVE = 60
_MAX_CLAVES = 10

#: Lo que se le pide al extractor, además de los items. Va al final de las instrucciones (texto
#: estable: el proveedor lo sirve desde caché). Habla de categorías, nunca de casos concretos.
#: La forma de la ficha y sus reglas: compartida por la extracción (`FICHA_INSTRUCTIONS`) y por el
#: relleno de fichas solas (`FICHA_ONLY_SYSTEM_PROMPT`). Cambiarla cambia el prefijo cacheado.
FICHA_SHAPE = (
    '{"fichas": [{"ids": [<id>, ...], '
    '"asunto": "<nombre corto y estable del asunto al que pertenece el mensaje: el curso, trámite, '
    "evento, programa, servicio, compra o proyecto concreto, como lo llamaría quien lo recibe; con "
    'sus nombres propios>", '
    '"organizacion": "<la organización o marca principal, o cadena vacía>", '
    '"tipo": "<clase de mensaje: invitación, recordatorio, factura, confirmación, aviso, tarea, '
    'resultado, boletín, promoción, alerta de seguridad…>", '
    '"claves": ["<de 5 a 8 palabras o expresiones que identifican el asunto; nada genérico>"]}]}. '
    "La ficha no resume el mensaje para leerlo: dice DE QUÉ ASUNTO es, para agruparlo con otros "
    "del mismo asunto. Siempre en español, conservando los nombres propios tal cual. Un mensaje "
    "sin asunto reconocible (publicidad, un boletín) igual lleva ficha, con el `tipo` que lo diga."
)

FICHA_INSTRUCTIONS = (
    "Además de los items, devolvé en la clave `fichas` del MISMO objeto JSON una FICHA por mensaje "
    "(una ráfaga con `ids` lleva una sola ficha con todos sus ids): " + FICHA_SHAPE
)

#: Relleno: la misma ficha, pedida sola (sin extracción de módulos), para mensajes que ya se
#: procesaron antes de que la ficha existiera o cuando cambia el molde.
FICHA_ONLY_SYSTEM_PROMPT = (
    "Sos un lector de mensajes personales. Te paso una lista de mensajes en JSON "
    "(`[{id, ts, text}]`). Devolvé SOLO un objeto JSON con una FICHA por mensaje "
    "(una ráfaga con `ids` lleva una sola ficha con todos sus ids): " + FICHA_SHAPE
)

#: Tokens de salida que cuesta una ficha, para subir el techo de la llamada por cada mensaje del
#: lote: el techo nunca debe ser el motivo de perder datos (se paga lo generado, no el tope).
FICHA_TOKENS_PER_MESSAGE = 90


@dataclass(frozen=True)
class Ficha:
    asunto: str
    organizacion: str = ""
    tipo: str = ""
    claves: tuple[str, ...] = ()

    def text(self) -> str:
        """El texto que se embebe: campos rotulados, en un orden fijo, sin partes vacías."""
        parts = [f"Asunto: {self.asunto}"]
        if self.organizacion:
            parts.append(f"Organización: {self.organizacion}")
        if self.tipo:
            parts.append(f"Tipo: {self.tipo}")
        if self.claves:
            parts.append("Claves: " + ", ".join(self.claves))
        return ". ".join(parts)


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, str | int | float) else ""


def _claves(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    out: list[str] = []
    seen: set[str] = set()
    for v in value:
        c = _clean(v, _MAX_CLAVE)
        if c and c.casefold() not in seen:
            seen.add(c.casefold())
            out.append(c)
        if len(out) >= _MAX_CLAVES:
            break
    return tuple(out)


def _ids_of(raw: Mapping[str, Any]) -> list[int]:
    ids: Any = raw.get("ids")
    if ids is None:
        ids = [raw.get("id")]
    if not isinstance(ids, list):
        ids = [ids]
    out: list[int] = []
    for i in ids:
        try:
            out.append(int(i))
        except (TypeError, ValueError):
            continue
    return out


def parse_fichas(content: str, *, lote: Collection[int]) -> dict[int, Ficha]:
    """Fichas de la respuesta del extractor, por inbox_id. Defensivo como `parse_items`: sin la
    clave `fichas`, JSON inválido o elementos raros → vacío; ids fuera del lote se ignoran (no se
    inventan mensajes); una ficha sin `asunto` no sirve; el primer id gana si viene repetido."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    raw_list = data.get("fichas")
    if isinstance(raw_list, dict):  # {"fichas": {"items": [...]}} (espejo del formato por módulo)
        raw_list = raw_list.get("items")
    if not isinstance(raw_list, list):
        return {}
    allowed = {int(i) for i in lote}
    out: dict[int, Ficha] = {}
    for raw in raw_list:
        if not isinstance(raw, dict):
            continue
        asunto = _clean(raw.get("asunto"), _MAX_ASUNTO)
        if not asunto:
            continue
        ficha = Ficha(
            asunto=asunto,
            organizacion=_clean(raw.get("organizacion"), _MAX_ORG),
            tipo=_clean(raw.get("tipo"), _MAX_TIPO),
            claves=_claves(raw.get("claves")),
        )
        for iid in _ids_of(raw):
            if iid in allowed and iid not in out:
                out[iid] = ficha
    return out


def save_fichas(
    conn: Connection,
    user_id: int,
    fichas: Mapping[int, Ficha],
    *,
    llm_call_id: int | None = None,
    embedder: Embedder | None = None,
) -> int:
    """Guarda las fichas que el mensaje aún no tiene (la primera gana) y embebe SOLO esas.
    Devuelve cuántas guardó. Sin embedder (apagado) guarda la ficha igual: el vector se puede
    calcular después (`embed_missing`)."""
    if not fichas:
        return 0
    ver = code_version()
    # Una fila por vez: hacen falta los ids que SÍ entraron (RETURNING) y son ≤ 10 por ventana.
    inserted: list[int] = []
    for iid, f in fichas.items():
        row = conn.execute(
            text(
                """
                INSERT INTO inbox_fichas
                    (user_id, inbox_id, asunto, organizacion, tipo, claves, llm_call_id,
                     code_version)
                VALUES (:u, :i, :a, :o, :t, CAST(:c AS TEXT[]), :call, :ver)
                ON CONFLICT (inbox_id) DO NOTHING
                RETURNING inbox_id
                """
            ),
            {
                "u": user_id,
                "i": int(iid),
                "a": f.asunto,
                "o": f.organizacion,
                "t": f.tipo,
                "c": list(f.claves),
                "call": llm_call_id,
                "ver": ver,
            },
        ).first()
        if row is not None:
            inserted.append(int(row[0]))
    if inserted:
        upsert_vectors(
            conn,
            user_id,
            SLUG_INBOX,
            [(iid, fichas[iid].text()) for iid in inserted],
            embedder=embedder or get_ficha_embedder(),
        )
    _log.info("fichas.saved", n=len(inserted), inbox_ids=inserted)
    return len(inserted)


def forget_fichas(conn: Connection, user_id: int, inbox_ids: Sequence[int]) -> int:
    """Suelta las fichas (y sus vectores) de esos mensajes: lo que hace `force` antes de
    re-extraer."""
    if not inbox_ids:
        return 0
    ids = [int(i) for i in inbox_ids]
    delete_vectors(conn, user_id, SLUG_INBOX, ids)
    res = conn.execute(
        text("DELETE FROM inbox_fichas WHERE user_id = :u AND inbox_id = ANY(:ids)"),
        {"u": user_id, "ids": ids},
    )
    return int(res.rowcount or 0)


def read_fichas(conn: Connection, user_id: int, inbox_ids: Iterable[int]) -> dict[int, Ficha]:
    rows = conn.execute(
        text(
            "SELECT inbox_id, asunto, organizacion, tipo, claves FROM inbox_fichas "
            "WHERE user_id = :u AND inbox_id = ANY(:ids)"
        ),
        {"u": user_id, "ids": [int(i) for i in inbox_ids]},
    ).all()
    return {
        int(r[0]): Ficha(
            str(r[1]), str(r[2] or ""), str(r[3] or ""), tuple(str(c) for c in (r[4] or []))
        )
        for r in rows
    }


def embed_missing(
    conn: Connection, user_id: int, *, limit: int = 500, embedder: Embedder | None = None
) -> int:
    """Embebe las fichas que no tienen vector del modelo vigente (se guardaron con el embedder
    apagado, o cambió `ficha_model`). Devuelve cuántas calculó."""
    emb = embedder or get_ficha_embedder()
    if emb is None:
        return 0
    rows = conn.execute(
        text(
            """
            SELECT f.inbox_id, f.asunto, f.organizacion, f.tipo, f.claves
            FROM inbox_fichas f
            WHERE f.user_id = :u
              AND NOT EXISTS (
                SELECT 1 FROM semantic_vectors v
                WHERE v.user_id = f.user_id AND v.slug = :slug AND v.ref_id = f.inbox_id
                  AND v.model = :m
              )
            ORDER BY f.inbox_id
            LIMIT :lim
            """
        ),
        {"u": user_id, "slug": SLUG_INBOX, "m": emb.model, "lim": limit},
    ).all()
    items = [
        (
            int(r[0]),
            Ficha(
                str(r[1]), str(r[2] or ""), str(r[3] or ""), tuple(str(c) for c in (r[4] or []))
            ).text(),
        )
        for r in rows
    ]
    return upsert_vectors(conn, user_id, SLUG_INBOX, items, embedder=emb)
