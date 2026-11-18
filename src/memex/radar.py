"""Radar: lo que quizás te interese pero no está confirmado.

Dos listas, deterministas, sin LLM propio:
- **Anuncios**: eventos del calendario con `commitment='anuncio'` (convocatorias, charlas, ferias
  con fecha que un correo anunció) en los próximos `dias`. «Me interesa» los vuelve
  `provisional` (entran a «Mis eventos» y al resumen); «descartar» los esconde del radar sin
  tocar el calendario.
- **Ofertas**: correos que el juez de relevancia etiquetó `tipo='oferta'` (descuento, promoción,
  precio) en los últimos `dias_ofertas`, y que vienen de quien ya te escribe cosas relevantes (el
  dominio del remitente tiene al menos un correo `relevant`) o que el gate ya marcó relevantes
  (p. ej. un descuento de tu wishlist). El resto de la publicidad sigue fuera.

Nada de acá es un compromiso ni un hecho: es el mapa de oportunidades para mirar cuando se
quiera (pedido del dueño, 2026-09-28). Descartes en `radar_dismissed` (0117).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.logging import get_logger

_log = get_logger("memex.radar")

KINDS: tuple[str, ...] = ("anuncio", "oferta")
DIAS_ANUNCIOS = 45
DIAS_OFERTAS = 30


def _remitentes(conn: Connection, inbox_ids: set[int]) -> dict[int, str]:
    if not inbox_ids:
        return {}
    rows = conn.execute(
        text(
            "SELECT id, COALESCE(NULLIF(payload->'from'->>'name', ''), payload->'from'->>'email', "
            "payload->>'sender_name', payload->>'chat_title') AS who "
            "FROM inbox WHERE id = ANY(:ids)"
        ),
        {"ids": sorted(inbox_ids)},
    ).all()
    return {int(r[0]): str(r[1]) for r in rows if r[1]}


def list_anuncios(
    conn: Connection, user_id: int, *, today: date, dias: int = DIAS_ANUNCIOS
) -> list[dict[str, Any]]:
    rows = (
        conn.execute(
            text(
                """
                SELECT c.id, c.title, c.starts_on, c.ends_on, c.start_time, c.end_time,
                       c.location, c.description,
                       (SELECT array_agg(DISTINCT x)
                          FROM mod_calendar_event_links l
                          JOIN mod_calendar_events e ON e.id = l.event_id,
                               unnest(e.source_inbox_ids) AS x
                         WHERE l.consolidated_id = c.id) AS inbox_ids
                FROM mod_calendar_consolidated c
                WHERE c.user_id = :u AND NOT c.deleted AND c.commitment = 'anuncio'
                  AND c.starts_on >= :hoy AND c.starts_on <= :hasta
                  AND NOT EXISTS (SELECT 1 FROM radar_dismissed d
                                   WHERE d.user_id = c.user_id AND d.kind = 'anuncio'
                                     AND d.item_id = c.id)
                ORDER BY c.starts_on, c.start_time NULLS LAST, c.id
                """
            ),
            {"u": user_id, "hoy": today, "hasta": today + timedelta(days=dias)},
        )
        .mappings()
        .all()
    )
    all_ids = {int(i) for r in rows for i in (r["inbox_ids"] or [])}
    who = _remitentes(conn, all_ids)
    out: list[dict[str, Any]] = []
    for r in rows:
        ids = sorted(int(i) for i in (r["inbox_ids"] or []))
        names = sorted({who[i] for i in ids if i in who})
        out.append(
            {
                "id": int(r["id"]),
                "title": str(r["title"]),
                "starts_on": r["starts_on"],
                "ends_on": r["ends_on"],
                "start_time": r["start_time"],
                "end_time": r["end_time"],
                "location": r["location"] or None,
                "description": str(r["description"] or "")[:300],
                "remitente": ", ".join(names) or None,
                "inbox_ids": ids,
            }
        )
    return out


def _known_domains(conn: Connection, user_id: int) -> set[str]:
    """Dominios que ya te mandaron algo `relevant`: «con ellos ya tratas»."""
    rows = conn.execute(
        text(
            "SELECT DISTINCT split_part(lower(i.payload->'from'->>'email'), '@', 2) "
            "FROM inbox i JOIN relevance_verdicts v ON v.inbox_id = i.id "
            "WHERE i.user_id = :u AND v.verdict = 'relevant' "
            "  AND i.payload->'from'->>'email' LIKE '%@%'"
        ),
        {"u": user_id},
    ).all()
    return {str(r[0]) for r in rows if r[0]}


def list_ofertas(
    conn: Connection, user_id: int, *, now: datetime, dias: int = DIAS_OFERTAS
) -> list[dict[str, Any]]:
    rows = (
        conn.execute(
            text(
                r"""
                SELECT i.id, i.occurred_at,
                       COALESCE(NULLIF(i.payload->'from'->>'name', ''),
                                i.payload->'from'->>'email') AS sender,
                       lower(i.payload->'from'->>'email') AS email,
                       COALESCE(i.payload->>'subject', '') AS subject,
                       left(regexp_replace(COALESCE(i.payload->>'body_text', ''), '\s+', ' ', 'g'),
                            220) AS snippet,
                       v.verdict
                FROM inbox i
                JOIN relevance_verdicts v ON v.inbox_id = i.id
                WHERE i.user_id = :u AND v.tipo = 'oferta' AND i.occurred_at >= :desde
                  AND NOT EXISTS (SELECT 1 FROM radar_dismissed d
                                   WHERE d.user_id = i.user_id AND d.kind = 'oferta'
                                     AND d.item_id = i.id)
                ORDER BY i.occurred_at DESC
                LIMIT 300
                """
            ),
            {"u": user_id, "desde": now - timedelta(days=dias)},
        )
        .mappings()
        .all()
    )
    known = _known_domains(conn, user_id)
    out: list[dict[str, Any]] = []
    for r in rows:
        email = str(r["email"] or "")
        domain = email.split("@", 1)[1] if "@" in email else ""
        relevant = r["verdict"] == "relevant"
        if relevant:
            motivo = "el gate lo marcó relevante para ti"
        elif domain and domain in known:
            motivo = f"{domain} ya te manda cosas relevantes"
        else:
            continue
        out.append(
            {
                "inbox_id": int(r["id"]),
                "occurred_at": r["occurred_at"],
                "sender": str(r["sender"] or ""),
                "sender_email": email,
                "subject": str(r["subject"]),
                "snippet": str(r["snippet"] or ""),
                "motivo": motivo,
                "relevant": relevant,
            }
        )
    return out


def dismiss(conn: Connection, user_id: int, kind: str, item_id: int) -> None:
    if kind not in KINDS:
        raise ValueError(f"kind inválido: {kind!r}")
    conn.execute(
        text(
            "INSERT INTO radar_dismissed (user_id, kind, item_id) VALUES (:u, :k, :i) "
            "ON CONFLICT DO NOTHING"
        ),
        {"u": user_id, "k": kind, "i": item_id},
    )
    _log.info("radar.dismiss", kind=kind, item_id=item_id)


def undismiss(conn: Connection, user_id: int, kind: str, item_id: int) -> bool:
    n = conn.execute(
        text("DELETE FROM radar_dismissed WHERE user_id = :u AND kind = :k AND item_id = :i"),
        {"u": user_id, "k": kind, "i": item_id},
    ).rowcount
    return bool(n)
