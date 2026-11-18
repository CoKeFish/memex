"""Salud de la sincronización de calendario: UNA fuente para la UI y el CLI `sync-status`.

Responde la pregunta del dueño «¿está funcionando?» en términos operables, sin jerga interna:
por cuenta, la última bajada (pull) y subida (push) con su edad y resultado, el estado del cursor
delta en llano, y si la sincronización AUTOMÁTICA está activa (daemon del scheduler + job
`calendar` habilitado — espejo de GET /processing/scheduler). El `overall` se decide acá
(server-side) para que dashboard y CLI nunca cuenten historias distintas.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.modules.calendar.dedup import PAIR_IS_CURRENT_SQL

#: Una bajada más vieja que esto ya no cuenta como «funcionando» (overall pasa a desactualizado).
STALE_AFTER_HOURS = 24.0


#: Cuánto puede quedar un posible duplicado sin decidir antes de contarse como «pegado» (un ciclo
#: del calendario lo resuelve en minutos; más de esto es que el juez no pudo o algo se rompió).
STUCK_AFTER_HOURS = 2.0


def duplicate_health(conn: Connection, user_id: int) -> dict[str, int]:
    """La vara de los duplicados, medida sobre lo que la persona VE y por un camino distinto al
    que los detecta (así una falla de la detección no se tapa a sí misma):

    - `undecided_pairs`: posibles duplicados vigentes que todavía nadie decidió.
    - `unreviewed_overlaps`: dos eventos PROPIOS vigentes que se pisan en el horario y sobre los
      que no hay NINGUNA decisión (ni «son el mismo» ni «son distintos»). Debe ser 0: o son una
      copia (se funden) o son un choque de verdad (queda dicho). Sale del detector de choques,
      que no mira el texto ni la compuerta del dedup.
    - `stuck_*`: los mismos, pero con más de `STUCK_AFTER_HOURS` sin resolverse."""
    live_pair = PAIR_IS_CURRENT_SQL
    stuck_mins = int(STUCK_AFTER_HOURS * 60)
    pairs = conn.execute(
        text(
            f"""
            SELECT count(*),
                   count(*) FILTER (
                     WHERE c.created_at < NOW() - make_interval(mins => :stuck))
              FROM mod_calendar_dedup_candidates c
              JOIN mod_calendar_events ea ON ea.id = c.event_a_id
              JOIN mod_calendar_events eb ON eb.id = c.event_b_id
             WHERE c.user_id = :uid AND c.status = 'candidate' AND {live_pair}
            """
        ),
        {"uid": user_id, "stuck": stuck_mins},
    ).one()
    overlaps = conn.execute(
        text(
            """
            SELECT count(*),
                   count(*) FILTER (
                     WHERE k.created_at < NOW() - make_interval(mins => :stuck))
              FROM mod_calendar_conflicts k
              JOIN mod_calendar_consolidated a ON a.id = k.consolidated_a_id AND NOT a.deleted
              JOIN mod_calendar_consolidated b ON b.id = k.consolidated_b_id AND NOT b.deleted
             WHERE k.user_id = :uid AND k.status = 'pending'
               AND COALESCE(k.occurs_on, GREATEST(a.starts_on, b.starts_on)) >= CURRENT_DATE
               AND a.commitment IN ('confirmado', 'provisional')
               AND b.commitment IN ('confirmado', 'provisional')
               AND NOT EXISTS (
                 SELECT 1
                   FROM mod_calendar_dedup_candidates c
                   JOIN mod_calendar_event_links la ON la.consolidated_id = a.id
                   JOIN mod_calendar_event_links lb ON lb.consolidated_id = b.id
                  WHERE c.status IN ('confirmed', 'rejected')
                    AND ((c.event_a_id = la.event_id AND c.event_b_id = lb.event_id)
                      OR (c.event_a_id = lb.event_id AND c.event_b_id = la.event_id)))
            """
        ),
        {"uid": user_id, "stuck": stuck_mins},
    ).one()
    return {
        "undecided_pairs": int(pairs[0]),
        "stuck_pairs": int(pairs[1]),
        "unreviewed_overlaps": int(overlaps[0]),
        "stuck_overlaps": int(overlaps[1]),
    }


def _age_hours(ts: datetime | None, *, now: datetime) -> float | None:
    if ts is None:
        return None
    return max(0.0, (now - ts).total_seconds() / 3600.0)


def _overall(accounts: list[dict[str, Any]]) -> str:
    enabled = [a for a in accounts if a["enabled"]]
    if not enabled:
        return "sin_cuentas"
    if any(a["last_pull_status"] == "error" for a in enabled):
        return "error"
    ages = [a["last_pull_age_hours"] for a in enabled if a["last_pull_age_hours"] is not None]
    if not ages:
        return "nunca"
    return "ok" if min(ages) < STALE_AFTER_HOURS else "desactualizado"


def sync_health(conn: Connection, user_id: int) -> dict[str, Any]:
    """Arma el estado de salud completo (shape de `CalendarSyncHealth`). Read-only."""
    now = datetime.now(UTC)
    account_rows = (
        conn.execute(
            text(
                """
                SELECT id, provider, account_label, enabled, write_back, last_sync_at,
                       (sync_token IS NOT NULL) AS has_cursor
                FROM mod_calendar_provider_accounts
                WHERE user_id = :uid
                ORDER BY id
                """
            ),
            {"uid": user_id},
        )
        .mappings()
        .all()
    )
    last_runs = {
        (int(r["provider_account_id"]), str(r["direction"])): r
        for r in conn.execute(
            text(
                """
                SELECT DISTINCT ON (provider_account_id, direction)
                       provider_account_id, direction, status, started_at
                FROM mod_calendar_sync_runs
                WHERE user_id = :uid AND provider_account_id IS NOT NULL
                ORDER BY provider_account_id, direction, id DESC
                """
            ),
            {"uid": user_id},
        )
        .mappings()
        .all()
    }

    accounts: list[dict[str, Any]] = []
    for a in account_rows:
        aid = int(a["id"])
        if a["has_cursor"]:
            cursor_state = "incremental"
        elif a["last_sync_at"] is not None:
            cursor_state = "full_resync_pendiente"
        else:
            cursor_state = "sin_primera_sync"
        pull = last_runs.get((aid, "ingress"))
        push = last_runs.get((aid, "egress"))
        accounts.append(
            {
                "account_id": aid,
                "provider": str(a["provider"]),
                "account_label": str(a["account_label"]),
                "enabled": bool(a["enabled"]),
                "write_back": bool(a["write_back"]),
                "cursor_state": cursor_state,
                "last_pull_at": pull["started_at"] if pull else None,
                "last_pull_status": str(pull["status"]) if pull else None,
                "last_pull_age_hours": _age_hours(pull["started_at"] if pull else None, now=now),
                "last_push_at": push["started_at"] if push else None,
                "last_push_status": str(push["status"]) if push else None,
            }
        )

    srow = (
        conn.execute(
            text(
                "SELECT daemon_enabled, enabled_jobs FROM scheduler_settings WHERE user_id = :uid"
            ),
            {"uid": user_id},
        )
        .mappings()
        .first()
    )
    daemon_enabled = bool(srow["daemon_enabled"]) if srow else False
    enabled_jobs = {
        j.strip() for j in str(srow["enabled_jobs"] if srow else "").split(",") if j.strip()
    }
    calendar_job_enabled = "calendar" in enabled_jobs
    last_cycle = conn.execute(
        text(
            "SELECT started_at FROM worker_runs "
            "WHERE user_id = :uid AND run_type = 'job' AND job = 'calendar' "
            "ORDER BY id DESC LIMIT 1"
        ),
        {"uid": user_id},
    ).scalar()

    return {
        "overall": _overall(accounts),
        "auto_sync_active": daemon_enabled and calendar_job_enabled,
        "daemon_enabled": daemon_enabled,
        "calendar_job_enabled": calendar_job_enabled,
        "last_cycle_at": last_cycle,
        "accounts": accounts,
        "duplicates": duplicate_health(conn, user_id),
    }
