// La conversación con el asistente guardada en el dispositivo: la usan el chat y el micrófono
// flotante, así lo que se dijo desde cualquier pantalla también queda en «Asistente».
import type { MensajeAsistente } from "./datos"

export interface Burbuja {
  id: string
  de: "yo" | "memex"
  texto: string
  botones?: MensajeAsistente["botones"]
  /** Lo que consultó, dibujado con las vistas de la app. */
  vistas?: MensajeAsistente["vistas"]
  /** Ya se apretó un botón de esta burbuja (no se vuelve a ofrecer). */
  usado?: boolean
  /** Nota de voz: segundos grabados. */
  audioSeg?: number
  /** Fotos que iban en el mensaje (las imágenes no se guardan en el dispositivo). */
  fotos?: number
  error?: boolean
  /** Lo dije yo pero no es un intercambio de la conversación guardada: un comando, un botón
   * apretado, o un mensaje que se detuvo o falló. */
  aparte?: boolean
}

/** Una conversación guardada en el servidor → las burbujas para pintarla (al retomarla). */
export function burbujasDeGuardada(
  mensajes: { de: "yo" | "memex"; texto: string; fotos: number; voz: boolean }[],
): Burbuja[] {
  return mensajes.map((m) => ({
    id: nuevoId(),
    de: m.de,
    texto: m.texto,
    fotos: m.fotos > 0 ? m.fotos : undefined,
    // Sin duración: de una nota vieja solo se sabe que fue de voz (y qué se entendió).
    audioSeg: m.voz && !m.texto ? 0 : undefined,
  }))
}

/** Quita el último intercambio de la pantalla: lo último que le dije al asistente y todo lo que
 * vino después. Lo que va `aparte` (un comando, un botón, un turno detenido) no cuenta como
 * intercambio: se va con él, pero no es lo que se deshace. */
export function sinUltimoIntercambio(burbujas: Burbuja[]): Burbuja[] {
  for (let i = burbujas.length - 1; i >= 0; i--) {
    if (burbujas[i].de === "yo" && !burbujas[i].aparte) return burbujas.slice(0, i)
  }
  return burbujas
}

const CLAVE = "memex:app:chat:v1"
export const MAX_GUARDADAS = 80

export function leerConversacion(): Burbuja[] {
  try {
    return JSON.parse(localStorage.getItem(CLAVE) ?? "[]") as Burbuja[]
  } catch {
    return []
  }
}

export function guardarConversacion(burbujas: Burbuja[]) {
  try {
    localStorage.setItem(CLAVE, JSON.stringify(burbujas.slice(-MAX_GUARDADAS)))
  } catch {
    // sin almacenamiento: la conversación dura esta visita
  }
}

/** Suma burbujas a la conversación guardada (el micrófono, fuera de la pantalla del chat). */
export function agregarAConversacion(nuevas: Burbuja[]) {
  guardarConversacion([...leerConversacion(), ...nuevas])
}

export function nuevoId(): string {
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
}

export function puedeGrabar(): boolean {
  return typeof window !== "undefined" && window.isSecureContext && !!navigator.mediaDevices?.getUserMedia
}

export function aBurbujas(mensajes: MensajeAsistente[]): Burbuja[] {
  return mensajes.map((m) => ({
    id: nuevoId(),
    de: "memex" as const,
    texto: m.texto,
    botones: m.botones,
    vistas: m.vistas,
  }))
}

/** Un turno que no contesta en este tiempo se da por perdido: mejor un error claro que «pensando»
 * para siempre (una subida que el túnel no dejaba pasar quedó colgada minutos, 2026-10-19). */
export const LIMITE_TURNO_MS = 150_000

export function conLimite<T>(p: Promise<T>, ms = LIMITE_TURNO_MS): Promise<T> {
  return new Promise((resolve, reject) => {
    const t = window.setTimeout(
      () => reject(new Error("no llegó respuesta; revisa la conexión y vuelve a intentarlo")),
      ms,
    )
    p.then(
      (v) => {
        window.clearTimeout(t)
        resolve(v)
      },
      (e: unknown) => {
        window.clearTimeout(t)
        reject(e instanceof Error ? e : new Error(String(e)))
      },
    )
  })
}
