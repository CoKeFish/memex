"""Trabajo DIFERIDO: mensajes que el procesamiento automático dejó pendientes porque el proveedor
del que dependen (codex, por suscripción) se quedó sin cuota.

No son fallas: no van a `work_item_failures`, no cuentan intentos ni disparan la alerta de cuota.
Esperan en `auto_processing.deferred` (`{"inbox_ids": [...], "provider": "codex", "since": …,
"retry_at": …}`) y, cuando llega `retry_at`, la corrida siguiente SONDEA al proveedor con una
llamada trivial; si volvió, procesa estos mensajes primero. Si no, corre la hora de reintento.

Antes el cliente esperaba hasta 6 horas adentro de la llamada y, como el planificador hace una
cosa a la vez, el calendario, las finanzas y los avisos se detenían con él (dueño, 2026-10-02).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.logging import get_logger

_log = get_logger("memex.processing.deferred")

#: Sin pista de cuándo vuelve la cuota, se vuelve a sondear cada tanto.
DEFAULT_RETRY = timedelta(minutes=30)
PROVIDER_CODEX = "codex"


@dataclass(frozen=True)
class Deferred:
    inbox_ids: tuple[int, ...]
    provider: str = ""
    since: datetime | None = None
    retry_at: datetime | None = None

    def due(self, now: datetime) -> bool:
        """¿Toca volver a intentar? Sin hora de reintento, sí."""
        return bool(self.inbox_ids) and (self.retry_at is None or now >= self.retry_at)

    def as_dict(self) -> dict[str, Any]:
        return {
            "inbox_ids": list(self.inbox_ids),
            "provider": self.provider,
            "since": self.since.isoformat() if self.since else None,
            "retry_at": self.retry_at.isoformat() if self.retry_at else None,
        }


def _ts(raw: Any) -> datetime | None:
    if not raw:
        return None
    ts = datetime.fromisoformat(str(raw))
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def read_deferred(conn: Connection, user_id: int) -> Deferred:
    raw = conn.execute(
        text("SELECT deferred FROM auto_processing WHERE user_id = :u"), {"u": user_id}
    ).scalar()
    data = dict(raw or {})
    ids = tuple(sorted({int(i) for i in (data.get("inbox_ids") or [])}))
    return Deferred(
        inbox_ids=ids,
        provider=str(data.get("provider") or ""),
        since=_ts(data.get("since")),
        retry_at=_ts(data.get("retry_at")),
    )


def _write(conn: Connection, user_id: int, d: Deferred) -> Deferred:
    conn.execute(
        text(
            "UPDATE auto_processing SET deferred = CAST(:d AS JSONB), updated_at = NOW() "
            "WHERE user_id = :u"
        ),
        {"u": user_id, "d": json.dumps(d.as_dict() if d.inbox_ids else {})},
    )
    return d if d.inbox_ids else Deferred(())


def add_deferred(
    conn: Connection,
    user_id: int,
    inbox_ids: Iterable[int],
    *,
    provider: str,
    retry_after_s: float | None,
    now: datetime,
) -> Deferred:
    """Suma mensajes a lo diferido y fija la hora de reintento: la que dijo el proveedor (o la
    pausa por defecto), nunca antes de la que ya había."""
    cur = read_deferred(conn, user_id)
    ids = tuple(sorted(set(cur.inbox_ids) | {int(i) for i in inbox_ids}))
    retry = now + (timedelta(seconds=retry_after_s) if retry_after_s else DEFAULT_RETRY)
    if cur.retry_at and cur.retry_at > retry:
        retry = cur.retry_at
    d = Deferred(ids, provider or cur.provider, cur.since or now, retry)
    _log.warning(
        "processing.deferred.added",
        user_id=user_id,
        provider=d.provider,
        n=len(ids),
        retry_at=retry.isoformat(),
    )
    return _write(conn, user_id, d)


def postpone(
    conn: Connection, user_id: int, *, retry_after_s: float | None, now: datetime
) -> Deferred:
    """El proveedor sigue sin cuota: corre la hora de reintento sin tocar la lista."""
    cur = read_deferred(conn, user_id)
    if not cur.inbox_ids:
        return cur
    retry = now + (timedelta(seconds=retry_after_s) if retry_after_s else DEFAULT_RETRY)
    return _write(conn, user_id, Deferred(cur.inbox_ids, cur.provider, cur.since, retry))


def clear_deferred(
    conn: Connection, user_id: int, inbox_ids: Iterable[int] | None = None
) -> Deferred:
    """Saca mensajes de lo diferido (todos si no se indica cuáles)."""
    cur = read_deferred(conn, user_id)
    if inbox_ids is None:
        return _write(conn, user_id, Deferred(()))
    gone = {int(i) for i in inbox_ids}
    rest = tuple(i for i in cur.inbox_ids if i not in gone)
    return _write(conn, user_id, Deferred(rest, cur.provider, cur.since, cur.retry_at))


def collect_deferred(results: Mapping[str, Any]) -> tuple[set[int], float | None]:
    """Lo que las etapas de `reprocess` dejaron pendiente: ids y el mayor plazo que dijo el
    proveedor (`deferred` / `retry_after_s` en el resumen de cada etapa)."""
    ids: set[int] = set()
    retry: float | None = None
    for summary in results.values():
        if not isinstance(summary, Mapping):
            continue
        for i in summary.get("deferred") or []:
            ids.add(int(i))
        r = summary.get("retry_after_s")
        if isinstance(r, int | float) and (retry is None or r > retry):
            retry = float(r)
    return ids, retry


async def provider_ready(provider: str) -> tuple[bool, float | None]:
    """Sonda mínima del proveedor: ¿ya tiene cuota? Devuelve (listo, segundos hasta reintentar
    si no). Una sola llamada trivial; no toca la base."""
    if provider == PROVIDER_CODEX:
        from memex.llm import breaker
        from memex.llm.codex import BREAKER_KEY, health_check

        left = breaker.seconds_left(BREAKER_KEY)
        if left:
            return False, left
        ok, detail = await health_check()
        if ok:
            return True, None
        _log.info("processing.deferred.probe_failed", provider=provider, detail=detail[:200])
        return False, breaker.seconds_left(BREAKER_KEY) or None
    return True, None
