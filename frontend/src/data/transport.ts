// Transporte (router /transport): el plan del día — un tramo por compromiso con lugar, en carro
// (con tráfico) y transporte público, con la hora de salida recomendada y el trazado de la ruta.
// `fetchTransportPlan` solo LEE la tabla; `recomputeTransportPlan` sí llama al proveedor (cuesta).

import { apiGet, apiPost } from "@/lib/api"

export interface TransportModeEstimate {
  durationS: number
  distanceM: number | null
  leaveAt: string
  arrivalAt: string | null
  /** null sin compromiso anterior contra el que medir. */
  fits: boolean | null
  /** Trazado codificado (algoritmo de Google); lo decodifica `lib/transport`. */
  polyline: string | null
  /** Transporte público: líneas usadas. */
  summary: string
}

export interface TransportPlace {
  id: number
  name: string
  address: string | null
  lat: number
  lng: number
  eventId: number | null
  title: string | null
}

export interface TransportLeg {
  eventId: number
  title: string
  date: string
  eventStart: string
  eventEnd: string | null
  /** casa | anterior | sin_origen */
  originKind: string
  origin: TransportPlace | null
  prevEnd: string | null
  dest: TransportPlace
  /** tramo | a_pie | mismo_lugar | vuelo | grueso | sin_origen | sin_ruta */
  kind: string
  /** ok | justo | no_llega | sin_datos | pasado */
  status: string
  bufferS: number
  travelS: number | null
  leaveAt: string | null
  recommendedMode: string | null
  modes: Record<string, TransportModeEstimate>
  computedAt: string
}

export interface TransportPlan {
  date: string
  horizonDays: number
  legs: TransportLeg[]
}

export interface TransportRecompute {
  days: { date: string; legs: number; calls: number; conflicts: number }[]
  calls: number
}

interface ModeApi {
  duration_s: number
  distance_m: number | null
  leave_at: string
  arrival_at: string | null
  fits: boolean | null
  polyline: string | null
  summary: string
}

interface PlaceApi {
  id: number
  name: string
  address?: string | null
  lat: number
  lng: number
  event_id?: number | null
  title?: string | null
}

interface LegApi {
  event_id: number
  title: string
  date: string
  event_start: string
  event_end: string | null
  origin_kind: string
  origin: PlaceApi | null
  prev_end: string | null
  dest: PlaceApi
  kind: string
  status: string
  buffer_s: number
  travel_s: number | null
  leave_at: string | null
  recommended_mode: string | null
  modes: Record<string, ModeApi>
  computed_at: string
}

interface PlanApi {
  date: string
  horizon_days: number
  legs: LegApi[]
}

function toPlace(p: PlaceApi): TransportPlace {
  return { id: p.id, name: p.name, address: p.address ?? null, lat: p.lat, lng: p.lng, eventId: p.event_id ?? null, title: p.title ?? null }
}

function toLeg(l: LegApi): TransportLeg {
  const modes: Record<string, TransportModeEstimate> = {}
  for (const [k, m] of Object.entries(l.modes ?? {})) {
    modes[k] = {
      durationS: m.duration_s,
      distanceM: m.distance_m ?? null,
      leaveAt: m.leave_at,
      arrivalAt: m.arrival_at ?? null,
      fits: m.fits ?? null,
      polyline: m.polyline ?? null,
      summary: m.summary ?? "",
    }
  }
  return {
    eventId: l.event_id,
    title: l.title,
    date: l.date,
    eventStart: l.event_start,
    eventEnd: l.event_end,
    originKind: l.origin_kind,
    origin: l.origin ? toPlace(l.origin) : null,
    prevEnd: l.prev_end,
    dest: toPlace(l.dest),
    kind: l.kind,
    status: l.status,
    bufferS: l.buffer_s,
    travelS: l.travel_s,
    leaveAt: l.leave_at,
    recommendedMode: l.recommended_mode,
    modes,
    computedAt: l.computed_at,
  }
}

export async function fetchTransportPlan(date: string): Promise<TransportPlan> {
  const raw = await apiGet<PlanApi>(`/transport/plan?date=${encodeURIComponent(date)}`)
  return { date: raw.date, horizonDays: raw.horizon_days, legs: raw.legs.map(toLeg) }
}

export interface TransportHorizon {
  horizonDays: number
  legs: TransportLeg[]
}

function addDaysIso(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number)
  return new Date(Date.UTC(y, m - 1, d) + n * 86_400_000).toISOString().slice(0, 10)
}

/** Los tramos de hoy y del horizonte del plan (hoy + N−1 días), en una sola lista. Solo lectura. */
export async function fetchTransportPlanHorizon(today: string): Promise<TransportHorizon> {
  const first = await fetchTransportPlan(today)
  const rest = await Promise.all(
    Array.from({ length: Math.max(0, first.horizonDays - 1) }, (_, i) => fetchTransportPlan(addDaysIso(today, i + 1))),
  )
  return { horizonDays: first.horizonDays, legs: [first, ...rest].flatMap((p) => p.legs) }
}

/** Recalcula el plan desde `date` por `days` días. Llama al proveedor (gasta) solo para los viajes
 * cuya caché venció; devuelve cuántas llamadas costó. */
export async function recomputeTransportPlan(date: string, days = 1): Promise<TransportRecompute> {
  return apiPost<TransportRecompute>(`/transport/plan/recompute?date=${encodeURIComponent(date)}&days=${days}`)
}
