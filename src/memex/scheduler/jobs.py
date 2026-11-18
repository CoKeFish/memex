"""Definición de los jobs del scheduler + el registry nombre→job + el ciclo de calendar.

Un `Job` presenta una interfaz uniforme `async (user_id) -> stats|None` sobre los workers
server-side (algunos sync, otros async). Los SÍNCRONOS se corren en un thread aparte
(`asyncio.to_thread`) para no bloquear el event loop del daemon.

Todos los jobs se DEFINEN acá, pero ninguno corre por default: el scheduler arranca desarmado
(`SchedulerSettings.enabled_jobs` vacío). Ver `memex.scheduler.config.build_jobs`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import text

from memex.classifier.worker import run_classification
from memex.db import connection
from memex.llm.client import LLMQuotaError
from memex.logging import get_logger
from memex.modules.calendar.consolidate import run_consolidation
from memex.modules.calendar.dedup_llm import run_curaduria as run_dedup_phase2
from memex.modules.calendar.merge_llm import run_merge
from memex.modules.calendar.module import recheck_candidates
from memex.modules.calendar.plazos import retire_task_deadlines
from memex.modules.calendar.sync import run_pull, run_push
from memex.modules.finance.consolidate import run_consolidation as run_finance_consolidation
from memex.modules.finance.dedup_llm import run_curaduria as run_finance_dedup_phase2
from memex.modules.finance.manual import reconcile_resolutions
from memex.modules.finance.remark import remark_phase1
from memex.modules.finance.subscriptions import detect as detect_subscriptions
from memex.modules.identidades.dedup_llm import run_merge_phase2
from memex.modules.identidades.hierarchy import run_organize
from memex.modules.identidades.sync import run_sync as run_identidades_sync
from memex.modules.orchestrator import run_extraction
from memex.modules.tareas.module import expire_overdue, relink_orphans
from memex.notifications.service import run_cycle as run_notifications_cycle
from memex.ocr.worker import run_ocr
from memex.processing.auto import run_auto_processing
from memex.relations.clusters_llm import run_cluster_partition
from memex.relations.cooccurrence import generate_cooccurrence
from memex.relations.maintenance import reconcile_graph
from memex.relations.per_message import ConfirmStats, run_per_message_confirm
from memex.relations.reconcile import detect_and_reconcile
from memex.relevance.candidates import run_relevance_detection
from memex.relevance.gate import run_relevance_gate
from memex.relevance.mining import run_rule_mining_cycle
from memex.respuestas.service import Stats as RespuestasStats
from memex.respuestas.service import run as run_respuestas_service
from memex.transport.job import run_transport_check, run_transport_plan

_log = get_logger("memex.scheduler.jobs")

#: Firma uniforme de un job: recibe el user_id y devuelve su stats (o None).
JobRun = Callable[[int], Awaitable[Any]]


@dataclass(frozen=True)
class Job:
    """Un trabajo agendable: nombre (literal grepeable), intervalo default ISO-8601 y la corrida."""

    name: str
    default_interval: str
    run: JobRun


def _sync(fn: Callable[[int], Any]) -> JobRun:
    """Adapta un worker SÍNCRONO a la firma async del Job, corriéndolo fuera del event loop."""

    async def _run(user_id: int) -> Any:
        return await asyncio.to_thread(fn, user_id)

    return _run


@dataclass
class LogPurgeStats:
    """Roll-up del purge de `log_events`: filas borradas + salud del sink al momento del corte."""

    deleted: int = 0
    sink_dropped: int = 0
    sink_db_errors: int = 0


async def run_respuestas(user_id: int) -> RespuestasStats:
    """Evalúa lo nuevo dirigido a la persona y deja en Gmail los borradores que falten (los de
    Outlook los recoge el cliente local)."""
    from memex.respuestas.borradores import dejar_en_gmail

    stats = await run_respuestas_service(user_id)
    await asyncio.to_thread(dejar_en_gmail, user_id)
    return stats


def run_log_purge(user_id: int) -> LogPurgeStats:
    """Poda el RUIDO viejo de `log_events` y reporta la salud del sink.

    Política: los logs NO se borran por default (`log_persist_retention_days=0` → no-op; son
    archivo, no caché). Con retención configurada (>0) se borra SOLO debug/info más viejo que
    N días — warnings/errores/critical se quedan PARA SIEMPRE (son el rastro que vale).

    Retención global (no por user): el sink persiste líneas de TODOS (incl. pre-auth/infra), así
    que el DELETE no filtra por `user_id` — el parámetro existe solo para cumplir la firma del Job.
    """
    from memex.config import settings  # import local: evita el ciclo config↔jobs al importar
    from memex.core.log_sink import sink_health

    retention_days = settings.log_persist_retention_days
    health = sink_health()
    if retention_days <= 0:  # retención apagada: nada que borrar, solo reportar salud
        return LogPurgeStats(
            deleted=0, sink_dropped=health["dropped"], sink_db_errors=health["db_errors"]
        )
    with connection() as conn:
        res = conn.execute(
            text(
                "DELETE FROM log_events WHERE level IN ('debug', 'info') "
                "AND ts < NOW() - make_interval(days => :d)"
            ),
            {"d": retention_days},
        )
    deleted = res.rowcount or 0
    _log.info(
        "log_purge.done",
        deleted=deleted,
        retention_days=retention_days,
        sink_dropped=health["dropped"],
        sink_db_errors=health["db_errors"],
    )
    return LogPurgeStats(
        deleted=deleted,
        sink_dropped=health["dropped"],
        sink_db_errors=health["db_errors"],
    )


@dataclass
class CalendarCycleStats:
    """Roll-up de un ciclo completo de calendar (pull→dedup→consolidate→merge→push).

    OJO: `errors`/`steps_failed` son agregados de VISIBILIDAD del ciclo y SOLAPAN con los
    contadores granulares de `mod_calendar_sync_runs` (que el dominio escribe por pull/push y el
    scheduler NO toca). No sumar entre tablas.
    """

    accounts: int = 0
    pulled: int = 0
    consolidated: int = 0
    pushed: int = 0
    errors: int = 0
    steps_failed: list[str] = field(default_factory=list)


def _enabled_accounts(user_id: int) -> list[tuple[int, bool]]:
    """(account_id, write_back) de las cuentas de proveedor habilitadas del user, por id."""
    with connection() as conn:
        rows = conn.execute(
            text(
                "SELECT id, write_back FROM mod_calendar_provider_accounts "
                "WHERE user_id = :uid AND enabled ORDER BY id"
            ),
            {"uid": user_id},
        ).all()
    return [(int(r[0]), bool(r[1])) for r in rows]


def _sweep_live_pairs(user_id: int) -> int:
    with connection() as conn:
        return recheck_candidates(conn, user_id, live_only=True)["new_candidates"]


def _retire_task_deadlines(user_id: int) -> int:
    with connection() as conn:
        return retire_task_deadlines(conn, user_id)


async def run_calendar_cycle(user_id: int) -> CalendarCycleStats:
    """Ciclo bidireccional completo de calendar para las cuentas habilitadas del user.

    Orden: pull (por cuenta) → dedup_phase2 → consolidación → merge (user-level, una vez) →
    push (solo cuentas `write_back`). pull/push son por-cuenta; dedup/consolidate/merge son
    user-level. Best-effort por PASO: un paso que falla se loguea, suma a `steps_failed` y no frena
    el resto. `LLMQuotaError` (saldo agotado) corta los pasos LLM restantes pero el push igual se
    intenta (es I/O de proveedor, no LLM).
    """
    cycle = CalendarCycleStats()
    accounts = _enabled_accounts(user_id)
    cycle.accounts = len(accounts)
    quota_exhausted = False

    # 1. pull (ingress) por cuenta
    for account_id, _wb in accounts:
        try:
            pull_stats = await run_pull(user_id, account_id)
            cycle.pulled += pull_stats.pulled
            cycle.errors += pull_stats.errors
        except Exception as e:  # best-effort por cuenta
            cycle.errors += 1
            cycle.steps_failed.append(f"pull:{account_id}")
            _log.warning(
                "scheduler.calendar.step_failed", step="pull", account_id=account_id, error=str(e)
            )

    # 1b. barrido de duplicados entre lo VIGENTE (determinista, sin LLM): la red por si un par no
    # se formó al ingresar. Lo que encuentre lo decide el paso siguiente.
    try:
        await asyncio.to_thread(_sweep_live_pairs, user_id)
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("sweep")
        _log.warning("scheduler.calendar.step_failed", step="sweep", error=str(e))

    # 1c. un plazo no es un evento: el que sea el vencimiento de una tarea del mismo mensaje se
    # retira (determinista; la consolidación y el push hacen el resto). Ver `plazos.py`.
    try:
        await asyncio.to_thread(_retire_task_deadlines, user_id)
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("plazos")
        _log.warning("scheduler.calendar.step_failed", step="plazos", error=str(e))

    # 2. dedup FASE 2 (LLM), user-level
    try:
        await run_dedup_phase2(user_id)
    except LLMQuotaError:
        quota_exhausted = True
        cycle.steps_failed.append("dedup:no_quota")
        _log.error("scheduler.calendar.aborted_no_quota", step="dedup")
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("dedup")
        _log.warning("scheduler.calendar.step_failed", step="dedup", error=str(e))

    # 3. consolidación (determinista, sync), user-level
    try:
        cons_stats = await asyncio.to_thread(run_consolidation, user_id)
        cycle.consolidated += cons_stats.consolidated
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("consolidate")
        _log.warning("scheduler.calendar.step_failed", step="consolidate", error=str(e))

    # 4. merge (LLM), user-level; se saltea si ya no hay saldo
    if not quota_exhausted:
        try:
            await run_merge(user_id)
        except LLMQuotaError:
            cycle.steps_failed.append("merge:no_quota")
            _log.error("scheduler.calendar.aborted_no_quota", step="merge")
        except Exception as e:
            cycle.errors += 1
            cycle.steps_failed.append("merge")
            _log.warning("scheduler.calendar.step_failed", step="merge", error=str(e))

    # 5. push (egress), solo cuentas write_back; corre aunque falte saldo (no es LLM)
    for account_id, write_back in accounts:
        if not write_back:
            continue
        try:
            push_stats = await run_push(user_id, account_id)
            cycle.pushed += push_stats.created + push_stats.updated + push_stats.deleted
            cycle.errors += push_stats.errors
        except Exception as e:  # best-effort por cuenta
            cycle.errors += 1
            cycle.steps_failed.append(f"push:{account_id}")
            _log.warning(
                "scheduler.calendar.step_failed", step="push", account_id=account_id, error=str(e)
            )

    return cycle


@dataclass
class FinanceCycleStats:
    """Roll-up de un ciclo de finance: dedup FASE 2 (LLM) + consolidación (determinista)."""

    confirmed: int = 0
    consolidated: int = 0
    subscriptions: int = 0
    errors: int = 0
    steps_failed: list[str] = field(default_factory=list)


async def run_finance_cycle(user_id: int) -> FinanceCycleStats:
    """Ciclo post-extracción de finance: dedup FASE 2 (LLM) → consolidación (determinista, sync).

    Corre DESPUÉS de `extract` (que ya resolvió identidad en la misma pasada): así el dedup de
    finanzas tiene la identidad disponible sin un `depends_on` duro (que lo apagaría cuando
    identidades esté off). Best-effort por PASO: un paso que falla se loguea y no frena el resto.
    `LLMQuotaError` (saldo agotado) corta el dedup pero la consolidación igual corre (no es LLM).
    """
    cycle = FinanceCycleStats()

    # 0. barrido determinista (sin LLM) de la FASE 1 sobre TODO lo cargado con las reglas
    #    vigentes: la red por si un par no se formó al ingresar (comparar al ingresar solo mira
    #    lo nuevo contra lo existente, y un cambio de regla no alcanzaba a lo ya cargado: un
    #    recibo y su fila del extracto quedaban contando dos veces sin que nadie los mirara).
    try:
        await asyncio.to_thread(remark_phase1, user_id)
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("sweep")
        _log.warning("scheduler.finance.step_failed", step="sweep", error=str(e))

    # 1. dedup FASE 2 (LLM), user-level
    try:
        dedup_stats = await run_finance_dedup_phase2(user_id)
        cycle.confirmed += dedup_stats.confirmed
    except LLMQuotaError:
        cycle.steps_failed.append("dedup:no_quota")
        _log.error("scheduler.finance.aborted_no_quota", step="dedup")
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("dedup")
        _log.warning("scheduler.finance.step_failed", step="dedup", error=str(e))

    # 2. consolidación (determinista, sync), user-level
    try:
        cons_stats = await asyncio.to_thread(run_finance_consolidation, user_id)
        cycle.consolidated += cons_stats.consolidated
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("consolidate")
        _log.warning("scheduler.finance.step_failed", step="consolidate", error=str(e))

    # 3. sobre lo consolidado, sin LLM: cerrar lo que el dueño dio por pagado si después llegó el
    #    recibo real (no contar dos veces) y releer las suscripciones. Antes el detector solo
    #    corría a mano (`memex-finance subs-detect`) y la lista quedaba vieja.
    try:
        cycle.subscriptions += await asyncio.to_thread(_finance_followup, user_id)
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("subscriptions")
        _log.warning("scheduler.finance.step_failed", step="subscriptions", error=str(e))

    return cycle


def _finance_followup(user_id: int) -> int:
    """Reconcilia resoluciones y corre el detector de suscripciones. Devuelve cuántas detectó."""
    with connection() as conn:
        reconcile_resolutions(conn, user_id)
        return detect_subscriptions(conn, user_id).detected


@dataclass
class IdentidadesCycleStats:
    """Roll-up de un ciclo de identidades (sync de contactos por cuenta → desempate LLM)."""

    accounts: int = 0
    synced: int = 0
    merged: int = 0
    linked: int = 0  # pertenencias («sub») seteadas por el organizador LLM
    errors: int = 0
    steps_failed: list[str] = field(default_factory=list)


def _identidades_accounts(user_id: int) -> list[int]:
    """Ids de las cuentas de proveedor de contactos habilitadas del user."""
    with connection() as conn:
        rows = conn.execute(
            text(
                "SELECT id FROM mod_identidades_provider_accounts "
                "WHERE user_id = :uid AND enabled ORDER BY id"
            ),
            {"uid": user_id},
        ).all()
    return [int(r[0]) for r in rows]


async def run_identidades_curate(user_id: int) -> Any:
    """Mantenimiento de la jerarquía de identidades con el curador (ver
    `identidades.curator.run_curator_maintenance`). Sin cuota que cortar (codex es suscripción)."""
    from memex.modules.identidades.curator import run_curator_maintenance

    return await run_curator_maintenance(user_id)


async def run_asuntos_assign(user_id: int) -> Any:
    """Asignador de asuntos sobre los mensajes relevantes aún no decididos (incremental; ver
    `asuntos.assign.run_pending`). En el pipeline por ventanas la etapa `asuntos` hace lo mismo
    por ventana; este job cubre lo que entró por otras vías."""
    from memex.modules.asuntos.assign import run_pending

    return await run_pending(user_id)


async def run_asuntos_curate(user_id: int) -> Any:
    """Mantenimiento de asuntos: reglas del sistema (inactividad, promoción) + curador codex
    (duplicados, nombres, cierres, relaciones). Ver `asuntos.curator.run_maintenance`."""
    from memex.modules.asuntos.curator import run_maintenance

    return await run_maintenance(user_id)


async def run_duplicados(user_id: int) -> dict[str, Any]:
    """Curador del catálogo: asuntos que son la misma cosa con otro nombre (`asuntos.duplicados`),
    lo suelto bajo su asunto paraguas (`asuntos.subasuntos`)
    y después tareas repetidas (`tareas.extract.recheck_duplicates(todas=True)`). Juez atómico;
    lo ya juzgado distinto no se vuelve a preguntar."""
    from memex.modules.asuntos.duplicados import barrer
    from memex.modules.asuntos.subasuntos import agrupar
    from memex.modules.tareas.extract import recheck_duplicates
    from memex.webcontext.client import WebContextError

    a = await barrer(user_id, apply=True)
    # Después de fundir, agrupar lo suelto bajo su paraguas (subasuntos). Sin cuota, mañana.
    grupos = 0
    try:
        g = await agrupar(user_id, apply=True)
        grupos = sum(len(x.colgados) for x in g.aplicados)
    except WebContextError as exc:  # codex sin cuota o caído: el agrupador espera a mañana
        _log.warning("duplicados.agrupar_fallo", user_id=user_id, error=str(exc)[:200])
    t = await recheck_duplicates(user_id, todas=True)
    return {
        "asuntos_pares": a.pares,
        "asuntos_juzgados": a.juzgados,
        "asuntos_fundidos": a.fundidos,
        "subasuntos_colgados": grupos,
        "tareas_revisadas": t.revisadas,
        "tareas_juzgadas": t.juzgadas,
        "tareas_fundidas": t.fundidas,
    }


async def run_identidades_cycle(user_id: int) -> IdentidadesCycleStats:
    """Ciclo del módulo identidades: sync (ingress) por cuenta habilitada → desempate LLM de los
    candidatos de merge. Best-effort por paso; `LLMQuotaError` corta el LLM. Las aristas reales del
    grafo las tejen los módulos al escribir; el ciclo del grafo (`run_graph_cycle`) corre aparte."""
    cycle = IdentidadesCycleStats()
    accounts = _identidades_accounts(user_id)
    cycle.accounts = len(accounts)
    for account_id in accounts:
        try:
            stats = await run_identidades_sync(user_id, account_id)
            cycle.synced += stats.pulled
            cycle.errors += stats.errors
        except Exception as e:  # best-effort por cuenta
            cycle.errors += 1
            cycle.steps_failed.append(f"sync:{account_id}")
            _log.warning(
                "scheduler.identidades.step_failed",
                step="sync",
                account_id=account_id,
                error=str(e),
            )
    # El mantenimiento por lotes (dedup phase-2 + jerarquía) está APAGADO por default: lo reemplaza
    # el resolvedor contextual por-correo (`identidades.module.dedup`). Se prende con
    # `batch_maintenance_enabled` cuando se reformule para convivir con el resolvedor. La
    # sincronización de contactos (arriba) NO se gatea.
    from memex.modules.identidades.settings import get_settings as get_resolver_settings

    with connection() as conn:
        if not get_resolver_settings(conn, user_id).batch_maintenance_enabled:
            _log.info("scheduler.identidades.batch_disabled", user_id=user_id)
            return cycle
    try:
        merge_stats = await run_merge_phase2(user_id)
        cycle.merged += merge_stats.merged
        cycle.errors += merge_stats.errors
    except LLMQuotaError:
        cycle.steps_failed.append("merge:no_quota")
        _log.error("scheduler.identidades.aborted_no_quota", step="merge")
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("merge")
        _log.warning("scheduler.identidades.step_failed", step="merge", error=str(e))
    # Organizar la jerarquía de pertenencia DESPUÉS del dedup (no linkear orgs que se van a fundir).
    try:
        organize_stats = await run_organize(user_id)
        cycle.linked += organize_stats.linked
        cycle.errors += organize_stats.errors
    except LLMQuotaError:
        cycle.steps_failed.append("organize:no_quota")
        _log.error("scheduler.identidades.aborted_no_quota", step="organize")
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("organize")
        _log.warning("scheduler.identidades.step_failed", step="organize", error=str(e))
    # La co-ocurrencia (incl. los correos densos, ALL-TYPE) la maneja ahora la confirmación
    # por-mensaje (`relations.per_message`, fase de PROPUESTA del job `graph_confirm`); el relevo
    # solo-identidad (`relations_llm`) se retiró.
    return cycle


@dataclass
class GraphCycleStats:
    """Roll-up de un ciclo del grafo: generación de co-ocurrencia + detección/reconciliación de
    cúmulos + validación LLM de los pendientes + mantenimiento."""

    detected: int = 0
    new_candidates: int = 0
    confirmed: int = 0
    rejected: int = 0
    errors: int = 0
    steps_failed: list[str] = field(default_factory=list)


def _graph_detect(user_id: int) -> Any:
    """generate_cooccurrence + detect_and_reconcile en una tx (sync, para `to_thread`). Genera las
    pistas (determinista) antes de detectar, para que la clusterización tenga co-ocurrencia fresca
    aunque el job de confirmación (`graph_confirm`) no haya corrido."""
    from memex.config import settings  # import local: estilo del módulo (evita ciclos al importar)

    with connection() as conn:
        generate_cooccurrence(conn, user_id, cap=settings.cooccurrence_cap)
        return detect_and_reconcile(conn, user_id)


def _graph_reconcile(user_id: int) -> None:
    """reconcile_graph en su tx (sync, para `to_thread`): poda huérfanas + reconcilia reales."""
    with connection() as conn:
        reconcile_graph(conn, user_id)


async def run_graph_cycle(user_id: int) -> GraphCycleStats:
    """Ciclo del grafo: generación de co-ocurrencia + detección/reconciliación de cúmulos
    (determinista, sync) → validación LLM de los pendientes → mantenimiento (reconcile). Best-effort
    por PASO: un paso que falla se loguea y no frena el resto. `LLMQuotaError` corta SOLO la
    validación (lo determinista ya corrió). Arranca APAGADO (no está en `enabled_jobs`)."""
    cycle = GraphCycleStats()
    try:
        r = await asyncio.to_thread(_graph_detect, user_id)
        cycle.detected = r.detected
        cycle.new_candidates = r.new_candidates
    except Exception as e:  # best-effort por paso
        cycle.errors += 1
        cycle.steps_failed.append("detect")
        _log.warning("scheduler.graph.step_failed", step="detect", error=str(e))
    try:
        v = await run_cluster_partition(user_id)
        cycle.confirmed += v.groups  # "confirmados" del ciclo = contextos (hijos) del partidor
        cycle.rejected += v.rejected
        cycle.errors += v.errors
    except LLMQuotaError:
        cycle.steps_failed.append("validate:no_quota")
        _log.error("scheduler.graph.aborted_no_quota", step="validate")
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("validate")
        _log.warning("scheduler.graph.step_failed", step="validate", error=str(e))
    try:  # mantenimiento al final: determinista, sin LLM
        await asyncio.to_thread(_graph_reconcile, user_id)
    except Exception as e:
        cycle.errors += 1
        cycle.steps_failed.append("reconcile")
        _log.warning("scheduler.graph.step_failed", step="reconcile", error=str(e))
    return cycle


async def run_graph_confirm(user_id: int) -> ConfirmStats:
    """Confirmación de co-ocurrencia POR-MENSAJE (con los presupuestos de settings). `LLMQuotaError`
    se captura acá: lo ya pagado se aplicó adentro ANTES de propagar; el resto queda pendiente para
    la próxima corrida. Arranca APAGADO (no está en `enabled_jobs`)."""
    try:
        return await run_per_message_confirm(user_id)
    except LLMQuotaError:
        _log.error("scheduler.graph_confirm.aborted_no_quota")
        return ConfirmStats(errors=1)


@dataclass
class TareasCycleStats:
    """Mantenimiento de tareas sin LLM: vencer lo que pasó de fecha y recolgar sueltas."""

    expired: int = 0
    relinked: int = 0
    dated: int = 0
    reminders: int = 0  #: recordatorios del calendario materializados como tarea


async def run_tareas_cycle(user_id: int) -> TareasCycleStats:
    """Determinista y gratis: cierra como `vencida` las tareas de curso/«próxima sesión» cuya fecha
    pasó, vuelve a colgar del asunto las extraídas que quedaron sueltas (con su fecha de próxima
    sesión si aplica) y materializa como tarea los recordatorios del calendario («Pagar
    arriendo…») que caen en la próxima semana (`tareas.recordatorios`)."""
    from datetime import datetime as _dt

    from memex.core.localtime import LOCAL_TZ
    from memex.modules.tareas.recordatorios import materialize_calendar_reminders

    def _run() -> TareasCycleStats:
        with connection() as conn:
            expired = expire_overdue(conn, user_id)
            st = relink_orphans(conn, user_id, apply=True)
            rem = materialize_calendar_reminders(conn, user_id, today=_dt.now(LOCAL_TZ).date())
        return TareasCycleStats(
            expired=len(expired), relinked=st["linked"], dated=st["dated"], reminders=rem.created
        )

    stats = await asyncio.to_thread(_run)
    _log.info("scheduler.tareas.done", user_id=user_id, **asdict(stats))
    return stats


# Registry de jobs. NOTA OCR: su claim de `media_assets` NO usa FOR UPDATE SKIP LOCKED → es seguro
# solo porque el scheduler corre los jobs EN SERIE. Si algún día se corren en paralelo, agregar
# SKIP LOCKED al worker de OCR antes de habilitar esa concurrencia.
_REGISTRY: dict[str, Job] = {
    "classify": Job("classify", "PT15M", _sync(run_classification)),
    "extract": Job("extract", "PT1H", run_extraction),
    "ocr": Job("ocr", "PT1H", run_ocr),
    "calendar": Job("calendar", "PT30M", run_calendar_cycle),
    "finance": Job("finance", "PT1H", run_finance_cycle),
    # Tareas: vencer lo que pasó de fecha + recolgar sueltas. Sin LLM.
    "tareas": Job("tareas", "PT6H", run_tareas_cycle),
    # Procesar lo NUEVO de los medios elegidos (chats, notas) con tope diario de gasto: cada
    # 10 min, todas las etapas, marca de agua por received_at (docs/procesamiento-automatico.md).
    "procesar_nuevos": Job("procesar_nuevos", "PT10M", run_auto_processing),
    "identidades": Job("identidades", "PT1H", run_identidades_cycle),
    # Salud de la jerarquía (curador codex): higiene + derivación + acotado + árbol incremental
    # (completo cada 7 días). Diario, APAGADO por default (no está en enabled_jobs).
    "identidades_curate": Job("identidades_curate", "P1D", run_identidades_curate),
    # Asuntos (storylines): asignador incremental sobre lo no decidido + curador diario. Ambos
    # APAGADOS por default (fuera de enabled_jobs); la etapa `asuntos` corre igual por ventana.
    "asuntos": Job("asuntos", "PT1H", run_asuntos_assign),
    "asuntos_curate": Job("asuntos_curate", "P1D", run_asuntos_curate),
    # Mensajes por responder: lo dirigido a la persona que pide contestar, con borrador (y el
    # borrador en Gmail). Una llamada por mensaje dirigido a ella; cierra lo ya respondido.
    "respuestas": Job("respuestas", "PT30M", run_respuestas),
    # Curador de duplicados (asuntos con otro nombre + tareas repetidas): juez atómico, diario.
    "duplicados": Job("duplicados", "P1D", run_duplicados),
    "relevance": Job("relevance", "P1D", _sync(run_relevance_detection)),
    # Gate de relevancia (correos) + mineria de reglas: apagados por default (fuera de
    # enabled_jobs); el gate igualmente corre dentro de las corridas de procesamiento.
    "relevance_gate": Job("relevance_gate", "PT1H", run_relevance_gate),
    "relevance_rules": Job("relevance_rules", "P1D", run_rule_mining_cycle),
    "graph": Job("graph", "P1D", run_graph_cycle),
    "graph_confirm": Job("graph_confirm", "P1D", run_graph_confirm),
    "log_purge": Job("log_purge", "P1D", _sync(run_log_purge)),
    # Daemon de transporte ("¿llego a tiempo?"): reactivo, arranca APAGADO (no está en
    # enabled_jobs). Cruza próximo evento (calendar) + ubicación (geo) + tiempo de viaje y avisa.
    "transport": Job("transport", "PT10M", run_transport_check),
    # Plan del día (S2): tramos de hoy y mañana en Uber y transporte público + avisos de choque.
    # Gasta llamadas a Maps solo cuando la caché de viajes venció. APAGADO por default.
    "transport_plan": Job("transport_plan", "PT30M", run_transport_plan),
    # Notificaciones: el MISMO ciclo que corre `memex-notifications daemon` (productores +
    # entregas). Alternativa al daemon propio para quien ya corre el scheduler; con PT1M los
    # recordatorios «N minutos antes» llegan a tiempo. APAGADO por default. Correr ambos es
    # seguro (encolar y entregar son idempotentes), pero basta uno.
    "notifications": Job("notifications", "PT1M", run_notifications_cycle),
}


def all_jobs() -> dict[str, Job]:
    """Copia del registry nombre→job (todos los jobs definidos, habilitados o no)."""
    return dict(_REGISTRY)
