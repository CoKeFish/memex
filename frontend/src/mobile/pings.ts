// Ubicación del celular → pings para `POST /gateway/location/pings`. Lógica pura (sin plugin ni
// red): convertir una lectura del GPS al contrato de la API, la **cadencia** (quieto se reporta
// cada tanto; en movimiento, seguido), la cola que sobrevive a cierres de la app (sin señal, los
// puntos esperan) y cuándo conviene mandar. Se prueba sola.

/** Una lectura del GPS tal como la entrega el plugin de ubicación en segundo plano. */
export interface WatcherLocation {
  latitude: number
  longitude: number
  /** Radio de incertidumbre horizontal en metros. */
  accuracy: number
  altitude: number | null
  altitudeAccuracy: number | null
  /** true si la generó software (emulador, app de ubicación falsa), no el GPS. */
  simulated: boolean
  /** Rumbo respecto al norte en grados, o null. */
  bearing: number | null
  /** Metros por segundo, o null. */
  speed: number | null
  /** Milisegundos desde epoch, o null. */
  time: number | null
}

/** El ping que entiende la API (`LocationPingIn`): posición + instante tz-aware, el resto opcional. */
export interface LocationPing {
  captured_at: string
  lat: number
  lng: number
  accuracy_m: number | null
  altitude_m: number | null
  heading: number | null
  speed_mps: number | null
  source: "device"
  metadata: Record<string, unknown>
}

/** La zona horaria del dispositivo (IANA), que el celular cambia solo al viajar. Va en cada ping
 * (`metadata.tz`) para que el servidor sepa en qué hora vive el dueño sin adivinarla por GPS. */
export function zonaDelDispositivo(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null
  } catch {
    return null
  }
}

export function toPing(loc: WatcherLocation, now: number = Date.now()): LocationPing {
  const heading = loc.bearing !== null && loc.bearing >= 0 && loc.bearing <= 360 ? loc.bearing : null
  const speed = loc.speed !== null && loc.speed >= 0 ? loc.speed : null
  const metadata: Record<string, unknown> = { app: "android" }
  const tz = zonaDelDispositivo()
  if (tz) metadata.tz = tz
  if (loc.simulated) metadata.simulated = true
  if (loc.altitudeAccuracy !== null) metadata.altitude_accuracy_m = loc.altitudeAccuracy
  return {
    captured_at: new Date(loc.time ?? now).toISOString(),
    lat: loc.latitude,
    lng: loc.longitude,
    accuracy_m: loc.accuracy >= 0 ? loc.accuracy : null,
    altitude_m: loc.altitude,
    heading,
    speed_mps: speed,
    source: "device",
    metadata,
  }
}

// ---- Cadencia: cuándo un punto se registra --------------------------------------------------
// Pedido del dueño: que el reporte dependa del desplazamiento. Quieto → un «sigo acá» cada tanto
// (minutos); en movimiento → seguido (segundos), pero solo cuando de verdad avanzó. Siempre se
// compara contra el ÚLTIMO PUNTO REGISTRADO, no contra la última lectura.

export interface Cadence {
  /** Quieto: cada cuántos segundos se vuelve a reportar la misma posición. */
  stillIntervalS: number
  /** En movimiento: como mucho un punto cada tantos segundos… */
  movingIntervalS: number
  /** …y solo si avanzó al menos tantos metros desde el último punto registrado. */
  movingDistanceM: number
}

export const DEFAULT_CADENCE: Cadence = { stillIntervalS: 600, movingIntervalS: 20, movingDistanceM: 30 }
export const CADENCE_KEY = "memex:ubicacion:cadencia"

const CADENCE_LIMITS = {
  stillIntervalS: [60, 24 * 3600],
  movingIntervalS: [5, 600],
  movingDistanceM: [10, 1000],
} as const

function clampInt(v: unknown, [lo, hi]: readonly [number, number], fallback: number): number {
  const n = typeof v === "number" ? v : Number(v)
  if (!Number.isFinite(n)) return fallback
  return Math.min(hi, Math.max(lo, Math.round(n)))
}

/** Completa lo que falte con el default y acota cada valor a un rango sensato. */
export function normalizeCadence(raw: Partial<Cadence> | null | undefined): Cadence {
  const r = raw ?? {}
  return {
    stillIntervalS: clampInt(r.stillIntervalS, CADENCE_LIMITS.stillIntervalS, DEFAULT_CADENCE.stillIntervalS),
    movingIntervalS: clampInt(r.movingIntervalS, CADENCE_LIMITS.movingIntervalS, DEFAULT_CADENCE.movingIntervalS),
    movingDistanceM: clampInt(r.movingDistanceM, CADENCE_LIMITS.movingDistanceM, DEFAULT_CADENCE.movingDistanceM),
  }
}

export function readCadence(storage: Pick<Storage, "getItem"> | null): Cadence {
  try {
    const raw = storage?.getItem(CADENCE_KEY)
    return normalizeCadence(raw ? (JSON.parse(raw) as Partial<Cadence>) : null)
  } catch {
    return { ...DEFAULT_CADENCE }
  }
}

export function writeCadence(storage: Pick<Storage, "setItem">, cadence: Cadence): void {
  storage.setItem(CADENCE_KEY, JSON.stringify(cadence))
}

/** Distancia sobre la esfera en metros (misma fórmula que `memex.geo.haversine_m`). */
export function haversineM(aLat: number, aLng: number, bLat: number, bLng: number): number {
  const rad = Math.PI / 180
  const dLat = (bLat - aLat) * rad
  const dLng = (bLng - aLng) * rad
  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(aLat * rad) * Math.cos(bLat * rad) * Math.sin(dLng / 2) ** 2
  return 2 * 6_371_000 * Math.asin(Math.min(1, Math.sqrt(h)))
}

/** Por qué se registró un punto: el primero, porque se movió, o porque sigue quieto. */
export type Motion = "inicio" | "movimiento" | "quieto"

/**
 * ¿Se registra `next`? Contra el último registrado: si avanzó al menos la distancia de movimiento
 * (y más que la imprecisión del GPS, para no inventar viajes con la señal bailando), se acepta
 * cuando pasó el intervalo de movimiento; si no avanzó, solo cuando pasó el intervalo de quieto.
 * `null` = se descarta.
 */
export function decideAccept(prev: LocationPing | null, next: LocationPing, cfg: Cadence): Motion | null {
  if (!prev) return "inicio"
  const dt = (Date.parse(next.captured_at) - Date.parse(prev.captured_at)) / 1000
  if (!Number.isFinite(dt) || dt < 0) return null
  const dist = haversineM(prev.lat, prev.lng, next.lat, next.lng)
  const moved = dist >= Math.max(cfg.movingDistanceM, next.accuracy_m ?? 0)
  if (moved) return dt >= cfg.movingIntervalS ? "movimiento" : null
  return dt >= cfg.stillIntervalS ? "quieto" : null
}

export const QUEUE_KEY = "memex:ubicacion:cola"
/** Tope de la cola sin señal (≈ un día caminando con filtro de 25 m). Lo más viejo se descarta. */
export const QUEUE_MAX = 2000
/** Cuántos pings viajan por envío. */
export const BATCH_SIZE = 100

type QueueStorage = Pick<Storage, "getItem" | "setItem">

/** Cola de pings pendientes de enviar, persistida en el dispositivo. */
export class PingQueue {
  private items: LocationPing[]
  private readonly storage: QueueStorage | null

  constructor(storage: QueueStorage | null) {
    this.storage = storage
    this.items = load(storage)
  }

  get size(): number {
    return this.items.length
  }

  push(ping: LocationPing): void {
    this.items.push(ping)
    if (this.items.length > QUEUE_MAX) this.items.splice(0, this.items.length - QUEUE_MAX)
    this.persist()
  }

  /** Los primeros `n` sin sacarlos: se quitan con `drop` cuando el servidor confirmó. */
  peek(n: number = BATCH_SIZE): LocationPing[] {
    return this.items.slice(0, n)
  }

  drop(n: number): void {
    this.items.splice(0, n)
    this.persist()
  }

  private persist(): void {
    try {
      this.storage?.setItem(QUEUE_KEY, JSON.stringify(this.items))
    } catch {
      // sin espacio o sin storage: la cola sigue en memoria
    }
  }
}

function load(storage: QueueStorage | null): LocationPing[] {
  try {
    const raw = storage?.getItem(QUEUE_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    return Array.isArray(parsed) ? (parsed as LocationPing[]) : []
  } catch {
    return []
  }
}

/** Entre un intento de envío y el siguiente (los puntos se agrupan; menos radio, menos batería). */
export const FLUSH_INTERVAL_MS = 20_000

/** ¿Toca intentar enviar? Hay algo, y pasó el intervalo desde el último intento (o el lote llenó). */
export function shouldFlush(
  pending: number,
  lastAttemptAt: number | null,
  now: number,
  intervalMs: number = FLUSH_INTERVAL_MS,
): boolean {
  if (pending <= 0) return false
  if (pending >= BATCH_SIZE) return true
  return lastAttemptAt === null || now - lastAttemptAt >= intervalMs
}
