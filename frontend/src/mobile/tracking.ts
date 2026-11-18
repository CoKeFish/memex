// Ubicación en segundo plano (solo en la app del celular). Un «vigía» del plugin entrega una
// lectura del GPS por segundo (sin filtro de distancia) aunque la app esté atrás o la pantalla
// apagada —Android lo exige con una notificación fija—. La cadencia (`pings.ts`) decide cuáles se
// registran: en movimiento, seguido; quieto, un «sigo acá» cada tanto. Todo lo dispara la lectura
// que empuja el plugin, NUNCA un temporizador de JavaScript: con la app atrás, Android congela los
// timers del WebView (medido: el primer tick salió y después silencio), pero las lecturas que
// empuja el código nativo sí llegan. Lo registrado va a la cola y se envía en lotes a
// `POST /gateway/location/pings` por HTTP nativo; sin señal, espera en el dispositivo. Al reabrir
// la app se retoma solo si la persona lo dejó prendido.
import { CapacitorHttp, registerPlugin } from "@capacitor/core"
import type {
  BackgroundGeolocationPlugin,
  Location as PluginLocation,
} from "@capacitor-community/background-geolocation"
import { App } from "@capacitor/app"
import { LocalNotifications } from "@capacitor/local-notifications"
import { useSyncExternalStore } from "react"
import { ApiError } from "@/lib/api"
import { isNative } from "@/lib/native"
import { apiBaseFor, currentServer } from "@/lib/server"
import {
  BATCH_SIZE,
  DEFAULT_CADENCE,
  PingQueue,
  decideAccept,
  normalizeCadence,
  readCadence,
  shouldFlush,
  toPing,
  writeCadence,
  type Cadence,
  type LocationPing,
  type Motion,
} from "./pings"

const BackgroundGeolocation = registerPlugin<BackgroundGeolocationPlugin>("BackgroundGeolocation")

export const ACTIVE_KEY = "memex:ubicacion:activa"
const NOTIFICATION = { backgroundTitle: "memex", backgroundMessage: "Registrando tu ubicación" }

export interface TrackingState {
  /** false en el navegador: ahí no hay GPS en segundo plano. */
  supported: boolean
  active: boolean
  cadence: Cadence
  /** Última lectura que entregó el GPS (se haya registrado o no). */
  lastFix: LocationPing | null
  /** Último punto registrado (el que viaja al servidor) y por qué. */
  lastAccepted: LocationPing | null
  lastMotion: Motion | null
  lastSentAt: string | null
  sentTotal: number
  pending: number
  error: string | null
}

let state: TrackingState = {
  supported: false,
  active: false,
  cadence: { ...DEFAULT_CADENCE },
  lastFix: null,
  lastAccepted: null,
  lastMotion: null,
  lastSentAt: null,
  sentTotal: 0,
  pending: 0,
  error: null,
}
const listeners = new Set<() => void>()
let watcherId: string | null = null
let queue: PingQueue | null = null
let lastAttemptAt: number | null = null
let flushing = false
let flushStartedAt = 0
/** Un envío que no respondió en este tiempo se da por perdido y se vuelve a intentar. */
const FLUSH_STALE_MS = 45_000

function emit(patch: Partial<TrackingState>): void {
  state = { ...state, ...patch }
  for (const l of listeners) l()
}

function subscribe(l: () => void): () => void {
  listeners.add(l)
  return () => listeners.delete(l)
}

function getState(): TrackingState {
  return state
}

export function useTracking(): TrackingState {
  return useSyncExternalStore(subscribe, getState, getState)
}

function storage(): Storage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage
  } catch {
    return null
  }
}

function getQueue(): PingQueue {
  queue ??= new PingQueue(storage())
  return queue
}

function readActive(): boolean {
  return storage()?.getItem(ACTIVE_KEY) === "1"
}

function persistActive(on: boolean): void {
  try {
    if (on) storage()?.setItem(ACTIVE_KEY, "1")
    else storage()?.removeItem(ACTIVE_KEY)
  } catch {
    // sin storage: al reabrir no se retoma solo
  }
}

function describe(e: unknown): string {
  if (e instanceof ApiError) return `HTTP ${e.status}: ${e.detail}`
  return e instanceof Error ? e.message : String(e)
}

// ---- Envío ----------------------------------------------------------------------------------

/**
 * POST directo por el plugin HTTP nativo, sin pasar por `fetch`. Medido con la app atrás: con el
 * `fetch` parchado el servidor recibía el lote, pero la lectura del cuerpo de la respuesta
 * (`res.json()`) quedaba diferida hasta volver al frente → el envío parecía colgado y el lote se
 * reenviaba (duplicados). La promesa del plugin sí se resuelve en segundo plano y ya trae el JSON.
 */
async function postPings(batch: LocationPing[]): Promise<number> {
  const srv = currentServer()
  if (!srv.url) throw new Error("sin servidor configurado")
  const headers: Record<string, string> = { "Content-Type": "application/json" }
  if (srv.token) headers["Authorization"] = `Bearer ${srv.token}`
  const res = await CapacitorHttp.request({
    url: `${apiBaseFor(srv.url)}/gateway/location/pings`,
    method: "POST",
    headers,
    data: { pings: batch },
    connectTimeout: 15_000,
    readTimeout: 20_000,
  })
  if (res.status < 200 || res.status >= 300) {
    const data = res.data as { detail?: unknown } | string | undefined
    const detail =
      typeof data === "object" && data && typeof data.detail === "string" ? data.detail : String(data ?? "")
    throw new ApiError(res.status, detail)
  }
  const data = res.data as { inserted?: number } | undefined
  return typeof data?.inserted === "number" ? data.inserted : batch.length
}

async function flush(): Promise<void> {
  const now = Date.now()
  if (flushing && now - flushStartedAt < FLUSH_STALE_MS) return
  const q = getQueue()
  const batch = q.peek(BATCH_SIZE)
  if (batch.length === 0) return
  flushing = true
  flushStartedAt = now
  lastAttemptAt = now
  // Trazas en la consola del WebView (logcat «Capacitor/Console»): es lo único que se ve de lo
  // que pasa con la app atrás.
  console.info("memex.ubicacion envío", batch.length)
  try {
    const inserted = await postPings(batch)
    q.drop(batch.length)
    console.info("memex.ubicacion enviado", inserted)
    emit({
      pending: q.size,
      sentTotal: state.sentTotal + inserted,
      lastSentAt: new Date().toISOString(),
      error: null,
    })
  } catch (e) {
    console.warn("memex.ubicacion envío falló", describe(e))
    emit({ pending: q.size, error: `No se pudo enviar al servidor: ${describe(e)}` })
    return
  } finally {
    flushing = false
  }
  // Quedó un atraso grande (estuvo sin señal): seguir vaciando sin esperar el intervalo.
  if (q.size >= BATCH_SIZE) void flush()
}

async function maybeFlush(force = false): Promise<void> {
  if (force || shouldFlush(getQueue().size, lastAttemptAt, Date.now())) await flush()
}

/** Enviar lo pendiente ya (botón «Enviar ahora»). */
export async function flushNow(): Promise<void> {
  await maybeFlush(true)
}

// ---- Registro con cadencia ------------------------------------------------------------------

/** Un punto que pasó la cadencia: a la cola, y al servidor (quieto: ya; moviéndose: en lote). */
function accept(ping: LocationPing, motion: Motion): void {
  const stamped: LocationPing = { ...ping, metadata: { ...ping.metadata, motion } }
  const q = getQueue()
  q.push(stamped)
  console.info("memex.ubicacion registrado", motion, stamped.captured_at, "pendientes", q.size)
  emit({ lastAccepted: stamped, lastMotion: motion, pending: q.size, error: null })
  void maybeFlush(motion !== "movimiento")
}

/** Cada lectura del GPS (≈ una por segundo): se registra o no según la cadencia, y de paso se
 * aprovecha para reintentar envíos pendientes (es el único «reloj» que late en segundo plano). */
function onFix(position: PluginLocation): void {
  const ping = toPing(position)
  const motion = decideAccept(state.lastAccepted, ping, state.cadence)
  emit({ lastFix: ping })
  if (motion) accept(ping, motion)
  else void maybeFlush()
}

// ---- Prender / apagar -----------------------------------------------------------------------

export async function startTracking(): Promise<void> {
  if (!isNative()) {
    emit({ error: "La ubicación en segundo plano solo funciona en la app del celular." })
    return
  }
  if (watcherId) return
  emit({ error: null })
  // Android 13+: la notificación fija del servicio necesita permiso; en versiones viejas no existe
  // el pedido y falla sin consecuencias.
  try {
    await LocalNotifications.requestPermissions()
  } catch {
    // ver arriba
  }
  try {
    watcherId = await BackgroundGeolocation.addWatcher(
      // Sin filtro de distancia: el plugin entrega cada lectura y la cadencia (JS) elige. Un filtro
      // nativo dejaría al «sigo acá» sin lecturas cuando no te movés.
      { ...NOTIFICATION, requestPermissions: true, stale: false, distanceFilter: 0 },
      (position, error) => {
        if (error) {
          emit({
            error:
              error.code === "NOT_AUTHORIZED"
                ? "Sin permiso de ubicación. En los ajustes de la app, permitila «todo el tiempo»."
                : error.message,
          })
          return
        }
        if (position) onFix(position)
      },
    )
  } catch (e) {
    emit({ error: describe(e) })
    return
  }
  persistActive(true)
  emit({ active: true, pending: getQueue().size })
}

export async function stopTracking(): Promise<void> {
  if (watcherId) {
    try {
      await BackgroundGeolocation.removeWatcher({ id: watcherId })
    } catch (e) {
      emit({ error: describe(e) })
    }
    watcherId = null
  }
  persistActive(false)
  emit({ active: false })
}

/** Cambiar la cadencia (se guarda en el dispositivo); rige desde la próxima lectura. */
export function setCadence(raw: Partial<Cadence>): Cadence {
  const cadence = normalizeCadence({ ...state.cadence, ...raw })
  const s = storage()
  if (s) writeCadence(s, cadence)
  emit({ cadence })
  return cadence
}

/** Abrir los ajustes de la app en Android (permisos de ubicación, batería). */
export async function openAppSettings(): Promise<void> {
  await BackgroundGeolocation.openSettings()
}

/**
 * Al arrancar la app: cargar la cadencia, retomar la ubicación si quedó prendida y, cada vez que
 * la app vuelve al frente, enviar lo pendiente. En el navegador no hace nada.
 */
export function resumeTracking(): void {
  if (!isNative()) return
  emit({ supported: true, cadence: readCadence(storage()), pending: getQueue().size })
  if (readActive()) void startTracking()
  void App.addListener("appStateChange", ({ isActive }) => {
    if (isActive) void maybeFlush(true)
  })
}
