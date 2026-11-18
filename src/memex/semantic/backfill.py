"""Relleno de FICHAS para mensajes que ya se procesaron sin ella.

La ficha nace en la extracción (`memex.semantic.fichas`), así que lo extraído ANTES de que
existiera —o antes de que se cambie el molde— no tiene vector. Esto lo cubre sin re-extraer
nada: una llamada corta por lote de mensajes que pide SOLO la ficha (`FICHA_ONLY_SYSTEM_PROMPT`),
la guarda y la embebe. No toca tareas, calendario, finanzas ni asuntos (re-extraer con `force`
borraría lo que la persona ya marcó: hecho, fundido, resuelto).

Qué entra: mensajes relevantes (veredicto `relevant`) de un medio, desde una fecha, sin ficha.
Costo: una llamada de volumen (consumidor `fichas_backfill`, DeepSeek por default) por lote de
`BATCH` mensajes; se registra en `llm_calls` con `purpose = fichas_backfill`.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.core.localtime import local_iso
from memex.core.observability import record_llm_call
from memex.db import connection
from memex.llm import ChatMessage, LLMClient, LLMError, aclose_llm, build_llm_client
from memex.logging import get_logger
from memex.processing.render import render_payload
from memex.semantic.fichas import (
    FICHA_ONLY_SYSTEM_PROMPT,
    FICHA_TOKENS_PER_MESSAGE,
    parse_fichas,
    save_fichas,
)
from memex.sources import kind_for_type, kind_types

_log = get_logger("memex.semantic.backfill")

CONSUMER = "fichas_backfill"
PURPOSE = "fichas_backfill"
#: Mensajes por llamada (como una ventana de extracción) y cuánto texto se manda por mensaje.
BATCH = 10
_BODY_CHARS = 4000
_MIN_TOKENS = 1024


@dataclass
class BackfillStats:
    selected: int = 0
    batches: int = 0
    fichas: int = 0
    errors: int = 0
    cost_usd: Decimal = Decimal("0")
    errors_detail: list[str] = field(default_factory=list)


def select_missing(
    conn: Connection,
    user_id: int,
    *,
    kinds: Sequence[str],
    since: date | None,
    limit: int,
) -> list[int]:
    """Mensajes relevantes de esos medios, desde `since`, sin ficha, en orden cronológico."""
    types = [t for t in kind_types() if kind_for_type(t).value in set(kinds)] if kinds else []
    sql = """
        SELECT i.id FROM inbox i
        JOIN sources s ON s.id = i.source_id
        JOIN relevance_verdicts v ON v.inbox_id = i.id AND v.verdict = 'relevant'
        WHERE i.user_id = :u
          AND NOT EXISTS (SELECT 1 FROM inbox_fichas f WHERE f.inbox_id = i.id)
          {types}
          {since}
        ORDER BY i.occurred_at, i.id
        LIMIT :lim
    """
    params: dict[str, Any] = {"u": user_id, "lim": limit}
    if types:
        params["types"] = types
    if since is not None:
        params["since"] = datetime.combine(since, datetime.min.time())
    rows = conn.execute(
        text(
            sql.format(
                types="AND s.type = ANY(:types)" if types else "",
                since="AND i.occurred_at >= :since" if since is not None else "",
            )
        ),
        params,
    ).all()
    return [int(r[0]) for r in rows]


def _render(conn: Connection, user_id: int, ids: Sequence[int]) -> tuple[str, list[int]]:
    rows = conn.execute(
        text(
            "SELECT i.id, i.occurred_at, i.payload, "
            "(SELECT string_agg(m.ocr_text, E'\\n' ORDER BY m.id) FROM media_assets m "
            " WHERE m.inbox_id = i.id AND m.ocr_status = 'ok' AND m.ocr_text <> '') AS ocr "
            "FROM inbox i WHERE i.user_id = :u AND i.id = ANY(:ids) ORDER BY i.occurred_at, i.id"
        ),
        {"u": user_id, "ids": [int(i) for i in ids]},
    ).all()
    items = []
    for r in rows:
        rendered = render_payload(dict(r[2] or {}), str(r[3] or ""))[:_BODY_CHARS]
        items.append({"id": int(r[0]), "ts": local_iso(r[1]), "text": rendered})
    return json.dumps(items, ensure_ascii=False), [int(r[0]) for r in rows]


async def backfill(
    user_id: int,
    *,
    kinds: Sequence[str] = ("email",),
    since: date | None = None,
    limit: int = 500,
    client: LLMClient | None = None,
    dry_run: bool = False,
) -> BackfillStats:
    """Pide y guarda la ficha de los mensajes que no la tienen. `dry_run`: solo cuenta."""
    stats = BackfillStats()
    with connection() as conn:
        ids = select_missing(conn, user_id, kinds=kinds, since=since, limit=limit)
    stats.selected = len(ids)
    if not ids or dry_run:
        return stats
    llm = client or build_llm_client(CONSUMER, user_id=user_id)
    owns = client is None
    try:
        for i in range(0, len(ids), BATCH):
            lote = ids[i : i + BATCH]
            with connection() as conn:
                messages_json, present = _render(conn, user_id, lote)
            if not present:
                continue
            msgs = [
                ChatMessage("system", FICHA_ONLY_SYSTEM_PROMPT),
                ChatMessage("user", "Mensajes (JSON):\n" + messages_json),
            ]
            started = datetime.now()
            try:
                result = await llm.complete(
                    msgs,
                    response_format="json_object",
                    temperature=0.0,
                    max_tokens=max(_MIN_TOKENS, FICHA_TOKENS_PER_MESSAGE * len(present) * 2),
                )
            except LLMError as e:
                stats.errors += 1
                stats.errors_detail.append(str(e)[:200])
                _log.warning("fichas.backfill.batch_error", inbox_ids=present, error=str(e)[:200])
                continue
            stats.batches += 1
            fichas = parse_fichas(result.content, lote=present)
            call_id = record_llm_call(
                user_id=user_id,
                purpose=PURPOSE,
                model=result.model,
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                cache_hit_tokens=result.usage.cache_hit_tokens,
                cost_usd=result.cost_usd,
                latency_ms=result.latency_ms,
                status="ok",
                metadata={"inbox_ids": present, "fichas": len(fichas)},
                response_text=result.content[:4000],
            )
            stats.cost_usd += result.cost_usd
            with connection() as conn:
                stats.fichas += save_fichas(conn, user_id, fichas, llm_call_id=call_id)
            _log.info(
                "fichas.backfill.batch",
                n=len(present),
                fichas=len(fichas),
                started=started.isoformat(timespec="seconds"),
            )
    finally:
        if owns:
            await aclose_llm(llm)
    _log.info(
        "fichas.backfill.done",
        user_id=user_id,
        selected=stats.selected,
        batches=stats.batches,
        fichas=stats.fichas,
        errors=stats.errors,
        cost_usd=str(stats.cost_usd),
    )
    return stats
