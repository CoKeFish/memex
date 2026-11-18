// Cliente HTTP mínimo contra la API de memex.
//
// Base relativa `/api` por default: en dev la mapea el proxy de Vite (ver vite.config.ts) y en
// prod la sirve el reverse proxy (nginx) en el mismo origen → sin CORS. `VITE_API_BASE`
// la sobrescribe si hiciera falta. `VITE_API_TOKEN` agrega el Bearer cuando MEMEX_AUTH_ENFORCED=true
// (en dev la auth está apagada y no se necesita token).
//
// En la app del celular el panel no tiene «mismo origen» (corre en https://localhost): la base y el
// token salen del servidor que la persona guardó en el dispositivo (`lib/server`), y `fetch` viaja
// por HTTP nativo (CapacitorHttp, ver capacitor.config.ts), así que tampoco hay CORS.

import { conPlazo, copias } from "@/lib/cache-respuestas"
import { marcarCopia, marcarFallo, marcarServidor, sinConexionReciente } from "@/lib/conexion"
import { apiBaseFor, currentServer } from "@/lib/server"

const ENV_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api"
const ENV_TOKEN = import.meta.env.VITE_API_TOKEN as string | undefined

/** Cuánto espera una lectura en primer plano antes de darla por caída y mostrar la copia local. */
const PLAZO_LECTURA_MS = 15_000
/** La prueba de fondo puede esperar más: nadie la está mirando. */
const PLAZO_FONDO_MS = 40_000

function base(): string {
  return apiBaseFor(currentServer().url, ENV_BASE)
}

function token(): string | undefined {
  return currentServer().token ?? ENV_TOKEN
}

export class ApiError extends Error {
  status: number
  detail: string
  constructor(status: number, detail: string) {
    super(`HTTP ${status}: ${detail}`)
    this.name = "ApiError"
    this.status = status
    this.detail = detail
  }
}

function buildHeaders(extra?: Record<string, string>): Record<string, string> {
  const h: Record<string, string> = { "Content-Type": "application/json", ...extra }
  const t = token()
  if (t) h["Authorization"] = `Bearer ${t}`
  return h
}

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = (await res.json()) as { detail?: unknown }
      detail = typeof body?.detail === "string" ? body.detail : JSON.stringify(body)
    } catch {
      // respuesta sin cuerpo JSON — nos quedamos con el statusText
    }
    throw new ApiError(res.status, detail)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

/**
 * Una lectura con copia local (`lib/cache-respuestas`): si el servidor responde, se guarda y se
 * devuelve; si NO se llega al servidor (sin red, el PC apagado, plazo vencido) y hay copia de esa
 * ruta, se devuelve la copia y el marco avisa «sin conexión» (`lib/conexion`). Un error HTTP es
 * otra cosa: el servidor sí respondió, y se propaga tal cual. Tras un fallo reciente la copia
 * sale al instante y el servidor se prueba por detrás, para no esperar el plazo en cada pantalla.
 */
function dispositivoSinRed(): boolean {
  return typeof navigator !== "undefined" && navigator.onLine === false
}

async function leerConCopia<T>(clave: string, pedir: () => Promise<T>): Promise<T> {
  // Con el dispositivo sin red (modo avión) ni vale la pena esperar: la copia, ya.
  if (sinConexionReciente() || dispositivoSinRed()) {
    const copia = await copias.leer<T>(clave)
    if (copia) {
      marcarCopia(copia.en)
      void revalidar(clave, pedir)
      return copia.valor
    }
  }
  let valor: T
  try {
    valor = await conPlazo(pedir(), PLAZO_LECTURA_MS)
  } catch (e) {
    if (e instanceof ApiError) throw e
    const copia = await copias.leer<T>(clave)
    if (!copia) {
      marcarFallo()
      throw e
    }
    marcarCopia(copia.en)
    return copia.valor
  }
  marcarServidor()
  void copias.guardar(clave, valor)
  return valor
}

const revalidando = new Set<string>()

/** Prueba el servidor sin que nadie espere; si contesta, actualiza la copia y avisa que volvió la
 * conexión (el marco vuelve a pedir lo que se ve). Una por ruta a la vez. */
async function revalidar<T>(clave: string, pedir: () => Promise<T>): Promise<void> {
  if (revalidando.has(clave)) return
  revalidando.add(clave)
  try {
    const valor = await conPlazo(pedir(), PLAZO_FONDO_MS)
    await copias.guardar(clave, valor)
    marcarServidor()
  } catch (e) {
    // Un error HTTP también es «hay conexión»: la lectura en primer plano lo mostrará.
    if (e instanceof ApiError) marcarServidor()
    else marcarFallo()
  } finally {
    revalidando.delete(clave)
  }
}

export async function apiGet<T>(path: string): Promise<T> {
  return leerConCopia<T>(path, async () =>
    handle<T>(await fetch(`${base()}${path}`, { credentials: "include", headers: buildHeaders() })),
  )
}

/**
 * GET de un blob binario (p. ej. el adjunto original desde /media/{id}) con el mismo Bearer que el
 * resto. Necesario porque `<img src>` / `<a href>` no mandan el header Authorization; el caller
 * envuelve el blob en un object URL. Los adjuntos ya abiertos quedan en la copia local (el
 * tiquete se ve en el avión).
 */
export async function apiGetBlob(path: string): Promise<Blob> {
  return leerConCopia<Blob>(`blob:${path}`, async () => {
    const res = await fetch(`${base()}${path}`, { credentials: "include", headers: buildHeaders() })
    if (!res.ok) {
      let detail = res.statusText
      try {
        const body = (await res.json()) as { detail?: unknown }
        detail = typeof body?.detail === "string" ? body.detail : detail
      } catch {
        // sin cuerpo JSON — nos quedamos con el statusText
      }
      throw new ApiError(res.status, detail)
    }
    return res.blob()
  })
}

export async function apiPost<T>(path: string, body?: unknown, opts?: { dryRun?: boolean }): Promise<T> {
  const extra: Record<string, string> = {}
  if (opts?.dryRun) extra["X-Dry-Run"] = "1"
  return handle<T>(
    await fetch(`${base()}${path}`, {
      method: "POST",
      credentials: "include",
      headers: buildHeaders(extra),
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  )
}

/**
 * POST de un archivo (multipart). No usa `buildHeaders` porque el navegador DEBE poner el
 * `Content-Type: multipart/form-data; boundary=…` él mismo: fijarlo a mano rompe el parseo.
 */
export async function apiUpload<T>(path: string, form: FormData): Promise<T> {
  const headers: Record<string, string> = {}
  const t = token()
  if (t) headers["Authorization"] = `Bearer ${t}`
  return handle<T>(
    await fetch(`${base()}${path}`, {
      method: "POST",
      credentials: "include",
      headers,
      body: form,
    }),
  )
}

export async function apiPatch<T>(path: string, body?: unknown): Promise<T> {
  return handle<T>(
    await fetch(`${base()}${path}`, {
      method: "PATCH",
      credentials: "include",
      headers: buildHeaders(),
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  )
}

export async function apiPut<T>(path: string, body?: unknown): Promise<T> {
  return handle<T>(
    await fetch(`${base()}${path}`, {
      method: "PUT",
      credentials: "include",
      headers: buildHeaders(),
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  )
}

export async function apiDelete<T>(path: string): Promise<T> {
  return handle<T>(
    await fetch(`${base()}${path}`, {
      method: "DELETE",
      credentials: "include",
      headers: buildHeaders(),
    }),
  )
}
