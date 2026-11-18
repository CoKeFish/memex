// Superficie del dominio CALENDAR contra la API real (no mocks). Como `finance.ts`/`email.ts`:
// funciones async + transforms snake_case → camelCase. La vista `/calendario` consume la capa
// consolidada + dedup + conflictos + sync, todo de SOLO LECTURA (GET /calendar/*).

import { apiGet, apiPatch, apiPost } from "@/lib/api"
import type {
  HoraLocal,
  PasoItinerario,
  CalendarAccountHealth,
  CalendarConflict,
  CalendarEventLite,
  CalendarOrigin,
  CalendarOutcome,
  CalendarRawMember,
  CalendarSettings,
  CalendarSyncHealth,
  CalendarSyncNowResult,
  CalendarSyncRun,
  ConsolidatedEvent,
  ConsolidatedEventLite,
  DedupDecision,
  EnlaceUtil,
  SesionDia,
  ProviderAccount,
  CalendarCommitment,
} from "@/types/domain"

// ---- Shapes crudos del API (snake_case) -------------------------------------------------------

interface RawMemberApi {
  id: number
  origin: CalendarOrigin
  provider: string | null
  source_inbox_ids: number[]
  evidence: string
  processing_outcome: CalendarOutcome
  is_winner: boolean
}

interface ConsolidatedApi {
  id: number
  title: string
  starts_on: string
  ends_on: string | null
  start_time: string | null
  end_time: string | null
  location: string
  description: string
  place_name: string | null
  place_address: string | null
  place_lat?: number | null
  place_lng?: number | null
  fuera_de_zona?: boolean
  member_count: number
  origins: CalendarOrigin[]
  protected: boolean
  priority_rank: number
  recurrence?: string[]
  recurrence_human?: string
  series_id?: string | null
  next_occurrences?: string[]
  occurrences?: string[]
  original_start_on?: string | null
  commitment?: CalendarCommitment
  commitment_evidence?: string
  origen_texto?: string
  enlaces?: EnlaceUtil[]
  sesiones?: SesionDia[]
  hora_local?: HoraLocal | null
  itinerario?: PasoItinerario[]
  members: RawMemberApi[]
}

interface EventLiteApi {
  id: number
  title: string
  starts_on: string
  start_time: string | null
  location: string
  origin: CalendarOrigin
  provider: string | null
  source_inbox_ids: number[]
}

interface DedupDecisionApi {
  id: number
  a: EventLiteApi
  b: EventLiteApi
  reason: string
  score: number | null
  status: DedupDecision["status"]
  decided_by: DedupDecision["decidedBy"]
  confidence: number | null
  rationale: string | null
  decided_at: string | null
}

interface ConsolidatedLiteApi {
  id: number
  title: string
  starts_on: string
  ends_on: string | null
  start_time: string | null
  end_time: string | null
  location: string
  priority_rank: number
  protected: boolean
}

interface ConflictApi {
  id: number
  a: ConsolidatedLiteApi
  b: ConsolidatedLiteApi
  reason: string
  status: CalendarConflict["status"]
  created_at: string
  instance_count: number
  recurring: boolean
  first_on: string
  last_on: string
}

interface SyncRunApi {
  id: number
  account: string
  direction: CalendarSyncRun["direction"]
  pulled: number
  created: number
  modified: number
  deleted: number
  unchanged: number
  dedup_pairs: number
  errors: number
  status: CalendarSyncRun["status"]
  started_at: string
  finished_at: string | null
}

interface ProviderAccountApi {
  id: number
  provider: string
  account_label: string
  calendar_id: string
  last_sync_at: string | null
  token_path_env: string | null
  account_id: number | null
  enabled: boolean
  write_back: boolean
  sync_token_present: boolean
  push_commitments: string[]
  push_past_days: number | null
}

interface AccountHealthApi {
  account_id: number
  provider: string
  account_label: string
  enabled: boolean
  write_back: boolean
  cursor_state: CalendarAccountHealth["cursorState"]
  last_pull_at: string | null
  last_pull_status: CalendarAccountHealth["lastPullStatus"]
  last_pull_age_hours: number | null
  last_push_at: string | null
  last_push_status: CalendarAccountHealth["lastPushStatus"]
}

interface SyncHealthApi {
  overall: CalendarSyncHealth["overall"]
  auto_sync_active: boolean
  daemon_enabled: boolean
  calendar_job_enabled: boolean
  last_cycle_at: string | null
  accounts: AccountHealthApi[]
}

interface SyncNowApi {
  pulled: number
  created: number
  modified: number
  deleted: number
  unchanged: number
  dedup_pairs: number
  errors: number
  groups: number
  orphans: number
  status: CalendarSyncNowResult["status"]
}

interface ListApi<T> {
  items: T[]
  next_cursor: number | null
}

// ---- Transforms ------------------------------------------------------------------------------

/** Las horas cruzan como TIME "HH:MM:SS"; la UI las quiere "HH:MM". */
function hhmm(t: string | null): string | null {
  return t ? t.slice(0, 5) : null
}

function toMember(m: RawMemberApi): CalendarRawMember {
  return {
    id: m.id,
    origin: m.origin,
    provider: m.provider,
    sourceInboxIds: m.source_inbox_ids,
    evidence: m.evidence,
    processingOutcome: m.processing_outcome,
    isWinner: m.is_winner,
  }
}

function toConsolidatedEvent(r: ConsolidatedApi): ConsolidatedEvent {
  return {
    id: r.id,
    title: r.title,
    startsOn: r.starts_on,
    endsOn: r.ends_on,
    startTime: hhmm(r.start_time),
    endTime: hhmm(r.end_time),
    location: r.location,
    description: r.description,
    placeName: r.place_name,
    placeAddress: r.place_address,
    placeLat: r.place_lat ?? null,
    placeLng: r.place_lng ?? null,
    fueraDeZona: r.fuera_de_zona ?? false,
    memberCount: r.member_count,
    origins: r.origins,
    protected: r.protected,
    priorityRank: r.priority_rank,
    members: r.members.map(toMember),
    recurrence: r.recurrence ?? [],
    recurrenceHuman: r.recurrence_human ?? "",
    seriesId: r.series_id ?? null,
    occurrences: r.occurrences ?? [],
    occursOn: null,
    originalStartOn: r.original_start_on ?? null,
    commitment: r.commitment ?? "anuncio",
    commitmentEvidence: r.commitment_evidence ?? "",
    origenTexto: r.origen_texto ?? "",
    enlaces: r.enlaces ?? [],
    sesiones: r.sesiones ?? [],
    horaLocal: r.hora_local ?? null,
    itinerario: r.itinerario ?? [],
  }
}

/**
 * Un maestro recurrente llega UNA vez con sus `occurrences` (la API ya expandió la RRULE dentro
 * del horizonte del dashboard): acá se vuelve una entrada por día para que la vista mensual y la
 * agenda lo pinten sin conocer RFC 5545. Mismo `id` (abrir cualquiera inspecciona el maestro). Un
 * maestro sin ocurrencias en el horizonte se deja tal cual (su inicio).
 *
 * El día que tiene aviso propio (la sesión de hoy, con su tema y su enlace) muestra lo de ese
 * aviso; los demás días, lo de la serie.
 */
export function expandOccurrences(events: ConsolidatedEvent[]): ConsolidatedEvent[] {
  const out: ConsolidatedEvent[] = []
  for (const e of events) {
    if (!e.occurrences || e.occurrences.length === 0) {
      out.push(e)
      continue
    }
    for (const day of e.occurrences) {
      const delDia = { ...e, startsOn: day, endsOn: null, occursOn: day }
      const sesion = e.sesiones?.find((s) => s.dia === day)
      out.push(sesion ? conSesion(delDia, sesion) : delDia)
    }
  }
  return out
}

/** El día de una serie con lo que dice el aviso de esa sesión: su nombre, su lugar, su detalle
 * y sus enlaces pisan los de la serie SOLO ese día; lo que el aviso no trae sigue siendo de la
 * serie. Si el aviso dice otro lugar, las coordenadas de la serie ya no valen para ese día. */
export function conSesion(e: ConsolidatedEvent, s: SesionDia): ConsolidatedEvent {
  const otroLugar = !!s.lugar && s.lugar !== e.location
  return {
    ...e,
    title: s.titulo || e.title,
    location: s.lugar || e.location,
    description: s.detalle || e.description,
    enlaces: s.enlaces.length > 0 ? s.enlaces : e.enlaces,
    serieTitulo: s.titulo && s.titulo !== e.title ? e.title : undefined,
    ...(otroLugar ? { placeName: null, placeAddress: null, placeLat: null, placeLng: null } : {}),
  }
}

function toEventLite(e: EventLiteApi): CalendarEventLite {
  return {
    id: e.id,
    title: e.title,
    startsOn: e.starts_on,
    startTime: hhmm(e.start_time),
    location: e.location,
    origin: e.origin,
    provider: e.provider,
    sourceInboxIds: e.source_inbox_ids,
  }
}

function toConsolidatedLite(e: ConsolidatedLiteApi): ConsolidatedEventLite {
  return {
    id: e.id,
    title: e.title,
    startsOn: e.starts_on,
    endsOn: e.ends_on,
    startTime: hhmm(e.start_time),
    endTime: hhmm(e.end_time),
    location: e.location,
    priorityRank: e.priority_rank,
    protected: e.protected,
  }
}

function toDedupDecision(r: DedupDecisionApi): DedupDecision {
  return {
    id: r.id,
    a: toEventLite(r.a),
    b: toEventLite(r.b),
    reason: r.reason,
    score: r.score,
    status: r.status,
    decidedBy: r.decided_by,
    confidence: r.confidence,
    rationale: r.rationale,
    decidedAt: r.decided_at,
  }
}

function toConflict(r: ConflictApi): CalendarConflict {
  return {
    id: r.id,
    a: toConsolidatedLite(r.a),
    b: toConsolidatedLite(r.b),
    reason: r.reason,
    status: r.status,
    createdAt: r.created_at,
    instanceCount: r.instance_count,
    recurring: r.recurring,
    firstOn: r.first_on,
    lastOn: r.last_on,
  }
}

function toSyncRun(r: SyncRunApi): CalendarSyncRun {
  return {
    id: r.id,
    account: r.account,
    direction: r.direction,
    pulled: r.pulled,
    created: r.created,
    modified: r.modified,
    deleted: r.deleted,
    unchanged: r.unchanged,
    dedupPairs: r.dedup_pairs,
    errors: r.errors,
    status: r.status,
    startedAt: r.started_at,
    finishedAt: r.finished_at,
  }
}

function toProviderAccount(r: ProviderAccountApi): ProviderAccount {
  // El cursor delta nunca cruza el wire: derivamos el estado de su presencia.
  const tokenState: ProviderAccount["tokenState"] = r.sync_token_present
    ? "delta"
    : r.last_sync_at
      ? "full-resync"
      : "never"
  return {
    id: r.id,
    provider: r.provider,
    accountLabel: r.account_label,
    calendarId: r.calendar_id,
    lastSyncAt: r.last_sync_at,
    syncTokenMasked: null, // la API no expone el token (ADR-001)
    tokenPathEnv: r.token_path_env,
    accountId: r.account_id ?? null,
    enabled: r.enabled,
    writeBack: r.write_back,
    pushCommitments: r.push_commitments ?? [],
    pushPastDays: r.push_past_days ?? null,
    tokenState,
  }
}

// ---- Fetchers --------------------------------------------------------------------------------

/**
 * Todos los eventos consolidados del usuario (GET /calendar/events), paginando por cursor igual que
 * `fetchFinanceTransactions`. El calendario mensual/agenda filtran por fecha en el cliente.
 */
export async function fetchCalendarEvents(max = 5000): Promise<ConsolidatedEvent[]> {
  const pageSize = 500
  const out: ConsolidatedEvent[] = []
  let cursor: number | null = null
  while (out.length < max) {
    const qs = new URLSearchParams({ limit: String(pageSize) })
    if (cursor != null) qs.set("cursor", String(cursor))
    const page = await apiGet<ListApi<ConsolidatedApi>>(`/calendar/events?${qs.toString()}`)
    out.push(...page.items.map(toConsolidatedEvent))
    if (page.next_cursor == null || page.items.length === 0) break
    cursor = page.next_cursor
  }
  return expandOccurrences(out)
}

export async function fetchDedupDecisions(): Promise<DedupDecision[]> {
  const page = await apiGet<ListApi<DedupDecisionApi>>("/calendar/dedup-candidates?limit=500")
  return page.items.map(toDedupDecision)
}

export async function fetchCalendarConflicts(): Promise<CalendarConflict[]> {
  const page = await apiGet<ListApi<ConflictApi>>("/calendar/conflicts?limit=500")
  return page.items.map(toConflict)
}

export async function fetchCalendarSyncRuns(): Promise<CalendarSyncRun[]> {
  const page = await apiGet<ListApi<SyncRunApi>>("/calendar/sync-runs?limit=100")
  return page.items.map(toSyncRun)
}

export async function fetchCalendarProviderAccounts(): Promise<ProviderAccount[]> {
  const page = await apiGet<{ items: ProviderAccountApi[] }>("/calendar/provider-accounts")
  return page.items.map(toProviderAccount)
}

function toAccountHealth(a: AccountHealthApi): CalendarAccountHealth {
  return {
    accountId: a.account_id,
    provider: a.provider,
    accountLabel: a.account_label,
    enabled: a.enabled,
    writeBack: a.write_back,
    cursorState: a.cursor_state,
    lastPullAt: a.last_pull_at,
    lastPullStatus: a.last_pull_status,
    lastPullAgeHours: a.last_pull_age_hours,
    lastPushAt: a.last_push_at,
    lastPushStatus: a.last_push_status,
  }
}

/** Salud de la sincronización (GET /calendar/sync-health) — la misma fuente que el CLI. */
export async function fetchCalendarSyncHealth(): Promise<CalendarSyncHealth> {
  const r = await apiGet<SyncHealthApi>("/calendar/sync-health")
  return {
    overall: r.overall,
    autoSyncActive: r.auto_sync_active,
    daemonEnabled: r.daemon_enabled,
    calendarJobEnabled: r.calendar_job_enabled,
    lastCycleAt: r.last_cycle_at,
    accounts: r.accounts.map(toAccountHealth),
  }
}

type CalendarSettingsWire = { llm_on_past_events: boolean; asiste_includes_declined: boolean }

function toCalendarSettings(r: CalendarSettingsWire): CalendarSettings {
  return { llmOnPastEvents: r.llm_on_past_events, asisteIncludesDeclined: r.asiste_includes_declined }
}

/** Perillas del módulo (GET /calendar/settings). */
export async function fetchCalendarSettings(): Promise<CalendarSettings> {
  return toCalendarSettings(await apiGet<CalendarSettingsWire>("/calendar/settings"))
}

/** Setea perillas del módulo (PATCH parcial: solo las claves presentes se tocan). */
export async function patchCalendarSettings(patch: Partial<CalendarSettings>): Promise<CalendarSettings> {
  const body: Record<string, boolean> = {}
  if (patch.llmOnPastEvents !== undefined) body.llm_on_past_events = patch.llmOnPastEvents
  if (patch.asisteIncludesDeclined !== undefined) body.asiste_includes_declined = patch.asisteIncludesDeclined
  return toCalendarSettings(await apiPatch<CalendarSettingsWire>("/calendar/settings", body))
}

/** «Sincronizar ahora»: pull + consolidación in-process (sin LLM ni push). */
export async function syncCalendarAccountNow(accountId: number): Promise<CalendarSyncNowResult> {
  const r = await apiPost<SyncNowApi>(`/calendar/accounts/${accountId}/sync`)
  return {
    pulled: r.pulled,
    created: r.created,
    modified: r.modified,
    deleted: r.deleted,
    unchanged: r.unchanged,
    dedupPairs: r.dedup_pairs,
    errors: r.errors,
    groups: r.groups,
    orphans: r.orphans,
    status: r.status,
  }
}
