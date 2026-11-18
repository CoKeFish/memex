"""Alertas de OBSERVABILIDAD de memex (lo interno: cuentas con credenciales caídas, ingestas
fallidas, workers colgados o en error, saldo LLM agotado, backlog de revisión). Cálculo puro
sobre una `Connection`; lo sirven
`GET /stats/alerts` (campana del dashboard) y el productor `sistema` del daemon de notificaciones
(audiencia `sistema`). Misma forma que `StatsAlert`: id estable por condición, severidad
(info|alta|critica), kind, title, detail, at, deep_link. `dedup` (opcional) es la clave con la
que el productor `sistema` evita repetir el aviso (default: id + instante).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, text

from memex.processing.deferred import read_deferred

#: Un worker en 'running' más de esto se considera colgado (daemon caído a media corrida).
_STALE = "interval '30 minutes'"
#: Trabajo diferido por cuota que lleva más de esto esperando: la cuota debió volver ya.
_DEFERRED_HOURS = 12
#: Marcadores en el mensaje de error que delatan un problema de saldo/cuota del LLM (402).
_QUOTA_MARKERS = ("402", "saldo", "quota", "insufficient")
#: Orden de severidad para que las más graves salgan primero.
SEV_RANK = {"critica": 0, "alta": 1, "info": 2}
#: Un posible duplicado que lleva más de esto sin decidirse ya no es «en curso»: está pegado.
_STUCK_MINUTES = 120
#: Una fuente que no se reporta hace más de esto está caída (el cliente de Outlook corre cada
#: 5 min; Gmail cada 15). Más de `_SILENT_CRITICAL_H` ya es crítica: se pierden días.
_SILENT_HOURS = 3
_SILENT_CRITICAL_H = 12


def compute_alerts(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    """Alertas REALES derivadas de la observabilidad: fuentes cuya ÚLTIMA ingesta falló, workers
    colgados o con error (saldo si el error lo delata) y backlog de revisión. Vacía = en orden.
    Ordenadas por severidad (críticas primero)."""
    out: list[dict[str, Any]] = []
    # 0. Cuentas cuyas credenciales ya NO sirven según la evidencia más reciente (chequeo o
    #    ingesta). Un aviso por cuenta y por día mientras siga caída (`dedup`), aunque el daemon
    #    la revalide cada pocas horas.
    from memex.core.account_health import effective_health

    accounts = (
        conn.execute(
            text("""
            SELECT id, alias, provider, health_status, last_health_check_at, health_detail,
                   health_code
            FROM accounts WHERE user_id = :uid AND enabled ORDER BY id
        """),
            {"uid": user_id},
        )
        .mappings()
        .all()
    )
    for a in accounts:
        eh = effective_health(
            conn, int(a["id"]), str(a["health_status"]), a["last_health_check_at"]
        )
        if eh.status not in ("unhealthy", "degraded"):
            continue
        at = eh.evidence_at
        day = at.date().isoformat() if at is not None else "na"
        detail = (
            str(a["health_detail"] or "")
            if eh.basis == "check"
            else "la última ingesta de esta cuenta falló"
        )
        if a["health_code"] == "reauth_required" and eh.basis == "check":
            detail += " → «Reconectar con Google» en /cuenta."
        out.append(
            {
                "id": f"account-{a['id']}",
                # Crítica: sin credenciales no entra NADA de esa cuenta hasta que el usuario actúe.
                "severity": "critica",
                "kind": "account-unhealthy",
                "title": f"Cuenta con error: {a['alias']} ({a['provider']})",
                "detail": detail or "las credenciales no funcionan",
                "at": at,
                "read": False,
                "deep_link": "/cuenta",
                "dedup": f"account-{a['id']}:{a['health_code'] or eh.status}:{day}",
            }
        )

    # 1. Fuentes cuya ÚLTIMA corrida de ingesta falló/abortó.
    failed = (
        conn.execute(
            text("""
            SELECT lr.source_id, s.name, lr.started_at, lr.error_class, lr.error_message
            FROM (
                SELECT DISTINCT ON (source_id) source_id, status, started_at,
                       error_class, error_message
                FROM ingestion_runs WHERE user_id = :uid
                ORDER BY source_id, started_at DESC
            ) lr
            JOIN sources s ON s.id = lr.source_id
            WHERE lr.status IN ('failed', 'aborted')
            ORDER BY lr.source_id
        """),
            {"uid": user_id},
        )
        .mappings()
        .all()
    )
    for r in failed:
        out.append(
            {
                "id": f"run-{r['source_id']}",
                "severity": "alta",
                "kind": "run-failed",
                "title": f"Ingesta fallida: {r['name']}",
                "detail": str(r["error_message"] or r["error_class"] or "la última corrida falló"),
                "at": r["started_at"],
                "read": False,
                "deep_link": "/pipeline",
            }
        )

    # 2. Workers: colgados (running > umbral) o con la última corrida en error.
    workers = (
        conn.execute(
            text(f"""
            SELECT DISTINCT ON (job) job, status, started_at, error,
                   (status = 'running' AND NOW() - started_at > {_STALE}) AS is_stale
            FROM worker_runs
            WHERE user_id = :uid AND run_type = 'job'
            ORDER BY job, started_at DESC
        """),
            {"uid": user_id},
        )
        .mappings()
        .all()
    )
    for w in workers:
        if w["is_stale"]:
            out.append(
                {
                    "id": f"stale-{w['job']}",
                    "severity": "alta",
                    "kind": "worker-stale",
                    "title": f"Worker {w['job']} colgado",
                    "detail": "lleva más de 30 min en 'running' — posible daemon caído",
                    "at": w["started_at"],
                    "read": False,
                    "deep_link": "/pipeline",
                }
            )
        elif w["status"] == "error":
            err = str(w["error"] or "")
            quota = any(m in err.lower() for m in _QUOTA_MARKERS)
            out.append(
                {
                    "id": f"worker-{w['job']}",
                    "severity": "critica" if quota else "alta",
                    "kind": "saldo" if quota else "run-failed",
                    "title": "Saldo/cuota LLM agotado" if quota else f"Worker {w['job']} falló",
                    "detail": err or "la última corrida terminó en error",
                    "at": w["started_at"],
                    "read": False,
                    "deep_link": "/pipeline",
                }
            )

    # 3. Backlog de revisión (dead-letter + conflictos de calendario pendientes).
    review = (
        conn.execute(
            text("""
            SELECT
              (SELECT COUNT(*) FROM work_item_failures
               WHERE user_id = :uid AND status = 'review') AS dl,
              (SELECT COUNT(*) FROM mod_calendar_conflicts
               WHERE user_id = :uid AND status = 'pending') AS cf,
              GREATEST(
                (SELECT MAX(updated_at) FROM work_item_failures
                 WHERE user_id = :uid AND status = 'review'),
                (SELECT MAX(created_at) FROM mod_calendar_conflicts
                 WHERE user_id = :uid AND status = 'pending')
              ) AS at
        """),
            {"uid": user_id},
        )
        .mappings()
        .one()
    )
    total = int(review["dl"]) + int(review["cf"])
    if total > 0:
        out.append(
            {
                "id": "review",
                "severity": "info",
                "kind": "review",
                "title": f"{total} ítems pendientes de revisión",
                "detail": "Dead-letter + conflictos de calendario esperan tu decisión.",
                "at": review["at"],
                "read": False,
                "deep_link": "/revision",
            }
        )

    # 4. Duplicados de calendario PEGADOS: posibles copias vigentes que llevan horas sin decidirse,
    #    o dos eventos propios a la misma hora que nadie revisó. Un ciclo normal los resuelve en
    #    minutos; si siguen ahí, el juez no pudo o la detección falló, y eso no puede pasar en
    #    silencio (tres veces la misma clase quedó doble sin que nada lo dijera).
    from memex.modules.calendar.health import duplicate_health

    dup = duplicate_health(conn, user_id)
    stuck = dup["stuck_pairs"] + dup["stuck_overlaps"]
    if stuck > 0:
        now = datetime.now(UTC)
        out.append(
            {
                "id": "calendar-duplicates",
                "severity": "alta",
                "kind": "calendar-duplicates",
                "title": f"{stuck} posibles duplicados en el calendario sin resolver",
                "detail": (
                    f"{dup['stuck_pairs']} pares esperan decisión y "
                    f"{dup['stuck_overlaps']} eventos tuyos se pisan sin que nadie los haya "
                    "revisado. Mientras tanto, lo nuevo no se envía a tu calendario externo."
                ),
                "at": now,
                "read": False,
                "deep_link": "/calendario",
                "dedup": f"calendar-duplicates:{now.date().isoformat()}",
            }
        )

    # 5. Lo mismo en finanzas: dos movimientos que podrían ser el mismo cobro (contaría doble) y
    #    llevan horas sin que el juez decida.
    fin_stuck = int(
        conn.execute(
            text(
                """
                SELECT count(*) FROM mod_finance_dedup_candidates
                 WHERE user_id = :uid AND status = 'candidate'
                   AND created_at < NOW() - make_interval(mins => :mins)
                """
            ),
            {"uid": user_id, "mins": _STUCK_MINUTES},
        ).scalar_one()
    )
    if fin_stuck > 0:
        now = datetime.now(UTC)
        out.append(
            {
                "id": "finance-duplicates",
                "severity": "alta",
                "kind": "finance-duplicates",
                "title": f"{fin_stuck} posibles cobros repetidos sin resolver",
                "detail": (
                    "Movimientos con el mismo monto que podrían ser el mismo pago visto por dos "
                    "fuentes. Mientras no se decidan, los totales pueden contar de más."
                ),
                "at": now,
                "read": False,
                "deep_link": "/finanzas",
                "dedup": f"finance-duplicates:{now.date().isoformat()}",
            }
        )

    # 6. Trabajo diferido por falta de cuota del proveedor de suscripción: esperar unas horas es
    # lo normal (la cuota se reinicia sola); más de medio día pendiente ya merece aviso.
    pending = read_deferred(conn, user_id)
    if pending.inbox_ids and pending.since is not None:
        now = datetime.now(UTC)
        hours = (now - pending.since).total_seconds() / 3600
        if hours >= _DEFERRED_HOURS:
            out.append(
                {
                    "id": "deferred-work",
                    "severity": "alta",
                    "kind": "deferred-work",
                    "title": (
                        f"{len(pending.inbox_ids)} mensajes esperan cuota de {pending.provider}"
                    ),
                    "detail": (
                        f"Llevan {hours:.0f} h sin poder procesarse porque el proveedor sigue sin "
                        "cuota. Se reintentan solos cuando vuelva; si no vuelve, revisá la "
                        "suscripción o cambiá el proveedor de esos jueces."
                    ),
                    "at": now,
                    "read": False,
                    "deep_link": "/pipeline",
                    "dedup": f"deferred-work:{now.date().isoformat()}",
                }
            )

    # 7. Fuentes CALLADAS: un cliente externo (Outlook) que dejó de reportarse, o una fuente que
    # el servidor consulta y hace horas no corre. Solo cuenta si el servidor SÍ estuvo andando
    # en ese tiempo (otra fuente corrió después): con el PC apagado no corre nada y no es culpa
    # de la fuente. El cliente de Outlook se cayó 5 días (2026-10-15 → 19) sin un solo aviso.
    out.extend(_fuentes_calladas(conn, user_id))

    # 8. WhatsApp CAÍDO: el vínculo no está «vinculado» (desconectado hace horas, sesión cerrada
    # o número bloqueado). No es una fuente que se consulte ni un cliente que se reporte, así que
    # el punto 7 no lo ve: del 2026-11-02 al 07 estuvo mudo (cliente desactualizado) sin aviso.
    out.extend(_whatsapp_caido(conn, user_id))

    out.sort(key=lambda a: SEV_RANK[str(a["severity"])])
    return out


#: Estados de `whatsapp_links` en los que no entra nada. «desconectado» se tolera `_SILENT_HOURS`
#: (tras un corte de red whatsmeow reconecta solo); «cerrado» y «baneado» avisan de una.
_WA_ESTADOS = {
    "desconectado": "desconectado",
    "cerrado": "con la sesión cerrada",
    "baneado": "con el número bloqueado",
}


def _whatsapp_caido(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    rows = (
        conn.execute(
            text(
                "SELECT account_id, status, last_event_at, last_error FROM whatsapp_links "
                "WHERE user_id = :uid AND status IN ('desconectado', 'cerrado', 'baneado')"
            ),
            {"uid": user_id},
        )
        .mappings()
        .all()
    )
    now = datetime.now(UTC)
    out: list[dict[str, Any]] = []
    for r in rows:
        desde = r["last_event_at"] or now
        horas = (now - desde).total_seconds() / 3600
        if r["status"] == "desconectado" and horas < _SILENT_HOURS:
            continue
        cuanto = f"{horas:.0f} h" if horas < 48 else f"{horas / 24:.0f} días"
        grave = r["status"] != "desconectado" or horas >= _SILENT_CRITICAL_H
        causa = r["last_error"] or "Se cortó la conexión y no volvió sola."
        out.append(
            {
                "id": f"whatsapp-down-{r['account_id']}",
                "severity": "critica" if grave else "alta",
                "kind": "whatsapp-down",
                "title": f"WhatsApp {_WA_ESTADOS[r['status']]} hace {cuanto}",
                "detail": (
                    f"{causa} Lo que escriban en los chats mientras tanto no entra a memex; al "
                    "reconectar, WhatsApp reenvía lo pendiente. Revisá el vínculo en /cuenta."
                ),
                "at": desde,
                "read": False,
                "deep_link": "/cuenta",
                "dedup": f"whatsapp-down-{r['account_id']}:{desde.isoformat()}",
            }
        )
    return out


def _fuentes_calladas(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    rows = (
        conn.execute(
            text(
                """
                SELECT s.id, s.name,
                       GREATEST(s.last_seen_at,
                                (SELECT MAX(r.started_at) FROM ingestion_runs r
                                  WHERE r.source_id = s.id)) AS visto
                  FROM sources s
                 WHERE s.user_id = :uid AND s.enabled
                   AND (s.last_seen_at IS NOT NULL OR s.fetch_schedule IS NOT NULL)
                """
            ),
            {"uid": user_id},
        )
        .mappings()
        .all()
    )
    now = datetime.now(UTC)
    out: list[dict[str, Any]] = []
    for r in rows:
        visto = r["visto"]
        if visto is None or (now - visto).total_seconds() < _SILENT_HOURS * 3600:
            continue
        # ¿El servidor anduvo después? Al menos 4 corridas de OTRA fuente desde entonces.
        otras = int(
            conn.execute(
                text(
                    "SELECT count(*) FROM ingestion_runs WHERE user_id = :uid "
                    "AND source_id <> :sid AND started_at > :desde"
                ),
                {"uid": user_id, "sid": r["id"], "desde": visto},
            ).scalar_one()
        )
        if otras < 4:
            continue
        horas = (now - visto).total_seconds() / 3600
        cuanto = f"{horas:.0f} h" if horas < 48 else f"{horas / 24:.0f} días"
        out.append(
            {
                "id": f"source-silent-{r['id']}",
                "severity": "critica" if horas >= _SILENT_CRITICAL_H else "alta",
                "kind": "source-stale",
                "title": f"No llega nada de {r['name']} hace {cuanto}",
                "detail": (
                    "La fuente no se reporta desde "
                    f"{visto.astimezone(UTC).strftime('%Y-%m-%d %H:%M')} UTC. Si es el cliente "
                    "local (Outlook), revisá que esté corriendo en el PC; lo que llegue mientras "
                    "tanto no entra a memex."
                ),
                "at": visto,
                "read": False,
                "deep_link": "/pipeline",
                "dedup": f"source-silent-{r['id']}:{visto.isoformat()}",
            }
        )
    return out
