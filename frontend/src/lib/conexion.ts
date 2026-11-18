// Estado de conexión del panel: si lo que se ve vino del servidor o de la copia guardada en el
// dispositivo (sin conexión: avión, sin datos, el PC apagado), y de cuándo es esa copia. La
// lógica es pura (se prueba sola); el store de abajo es lo mínimo para que React la lea.
import { useSyncExternalStore } from "react"

export interface Conexion {
  /** true = la última lectura no alcanzó al servidor y se sirvió la copia guardada. */
  sinConexion: boolean
  /** Momento (ms) de la copia MÁS VIEJA que se está mostrando; null si todo vino del servidor. */
  copiaDe: number | null
  /** Último fallo de transporte (ms): mientras sea reciente, las lecturas sirven la copia al
   * instante y prueban el servidor por detrás, en vez de esperar el plazo en cada pantalla. */
  ultimoFallo: number | null
}

export const INICIAL: Conexion = { sinConexion: false, copiaDe: null, ultimoFallo: null }

/** Cuánto dura «sin conexión reciente»: dentro de esta ventana no se vuelve a esperar al servidor
 * en primer plano. */
export const VENTANA_FALLO_MS = 20_000

export function alServirCopia(c: Conexion, guardadaEn: number, ahora: number): Conexion {
  return {
    sinConexion: true,
    copiaDe: c.copiaDe == null ? guardadaEn : Math.min(c.copiaDe, guardadaEn),
    ultimoFallo: ahora,
  }
}

/** Falló el transporte y no había copia: queda registrado el fallo, sin cambiar lo que se ve. */
export function alFallarSinCopia(c: Conexion, ahora: number): Conexion {
  return { ...c, ultimoFallo: ahora }
}

/** El servidor contestó: se ve lo suyo, sin aviso ni fallo reciente. */
export function alResponderServidor(): Conexion {
  return INICIAL
}

export function falloReciente(c: Conexion, ahora: number): boolean {
  return c.ultimoFallo != null && ahora - c.ultimoFallo < VENTANA_FALLO_MS
}

const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

function hhmm(d: Date): string {
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`
}

function mismoDia(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
}

/** «de hace un momento», «de hoy 14:32», «de ayer 09:10», «del 21 oct 09:10». */
export function describirCopia(copiaDe: number, ahora: number): string {
  if (ahora - copiaDe < 60_000) return "de hace un momento"
  const d = new Date(copiaDe)
  const hoy = new Date(ahora)
  if (mismoDia(d, hoy)) return `de hoy ${hhmm(d)}`
  const ayer = new Date(hoy)
  ayer.setDate(hoy.getDate() - 1)
  if (mismoDia(d, ayer)) return `de ayer ${hhmm(d)}`
  return `del ${d.getDate()} ${MESES[d.getMonth()]} ${hhmm(d)}`
}

// ---- Store ------------------------------------------------------------------------------------

let estado: Conexion = INICIAL
const oyentes = new Set<() => void>()

function publicar(siguiente: Conexion): void {
  if (
    siguiente.sinConexion === estado.sinConexion &&
    siguiente.copiaDe === estado.copiaDe &&
    siguiente.ultimoFallo === estado.ultimoFallo
  )
    return
  estado = siguiente
  for (const o of oyentes) o()
}

export function conexionActual(): Conexion {
  return estado
}

export function marcarCopia(guardadaEn: number): void {
  publicar(alServirCopia(estado, guardadaEn, Date.now()))
}

export function marcarFallo(): void {
  publicar(alFallarSinCopia(estado, Date.now()))
}

export function marcarServidor(): void {
  publicar(alResponderServidor())
}

/** La persona pidió reintentar: se olvida el fallo reciente para que la próxima lectura vaya al
 * servidor en primer plano (y espere su plazo completo). */
export function reintentar(): void {
  publicar({ ...estado, ultimoFallo: null })
}

export function sinConexionReciente(): boolean {
  return falloReciente(estado, Date.now())
}

function suscribir(o: () => void): () => void {
  oyentes.add(o)
  return () => {
    oyentes.delete(o)
  }
}

export function useConexion(): Conexion {
  return useSyncExternalStore(suscribir, conexionActual, conexionActual)
}
