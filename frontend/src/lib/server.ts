// A qué servidor habla el panel. En el navegador no hace falta nada: pega a `/api` del mismo origen
// y el proxy (Vite o nginx) lo lleva a la API. En la app del celular el panel corre dentro de un
// WebView (origen https://localhost) y el servidor es el PC: la persona escribe su dirección una
// vez (p. ej. la de Tailscale) y queda guardada en el dispositivo. Nunca vive en el código ni en
// el repo. Lógica pura: se prueba sola.

export const SERVER_URL_KEY = "memex:servidor:url"
export const SERVER_TOKEN_KEY = "memex:servidor:token"

export interface ServerConfig {
  /** Origen del panel/API, sin barra final ni `/api` (p. ej. `https://mi-pc.ejemplo.ts.net`). */
  url: string | null
  /** Bearer de la API, solo si el servidor exige login (`MEMEX_AUTH_ENFORCED=true`). */
  token: string | null
}

/**
 * Limpia lo que escribió la persona: quita espacios, agrega `https://` si no puso esquema, saca
 * la barra final y un `/api` de más. Devuelve null si no queda una URL http(s) válida.
 */
export function normalizeServerUrl(raw: string): string | null {
  let s = raw.trim()
  if (!s) return null
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = `https://${s}`
  let url: URL
  try {
    url = new URL(s)
  } catch {
    return null
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return null
  if (!url.hostname) return null
  let path = url.pathname.replace(/\/+$/, "")
  if (path.toLowerCase().endsWith("/api")) path = path.slice(0, -4)
  return `${url.protocol}//${url.host}${path}`
}

/** Base de la API para un servidor dado: `${url}/api` (mismo contrato que el proxy del panel). */
export function apiBaseFor(serverUrl: string | null, fallback = "/api"): string {
  return serverUrl ? `${serverUrl}/api` : fallback
}

export function readServer(storage: Pick<Storage, "getItem"> | null): ServerConfig {
  if (!storage) return { url: null, token: null }
  try {
    const url = storage.getItem(SERVER_URL_KEY)
    const token = storage.getItem(SERVER_TOKEN_KEY)
    return { url: url || null, token: token || null }
  } catch {
    return { url: null, token: null }
  }
}

export function writeServer(
  storage: Pick<Storage, "setItem" | "removeItem">,
  cfg: ServerConfig,
): void {
  if (cfg.url) storage.setItem(SERVER_URL_KEY, cfg.url)
  else storage.removeItem(SERVER_URL_KEY)
  if (cfg.token) storage.setItem(SERVER_TOKEN_KEY, cfg.token)
  else storage.removeItem(SERVER_TOKEN_KEY)
}

function browserStorage(): Storage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage
  } catch {
    return null
  }
}

/** El servidor configurado en este dispositivo (vacío en el navegador: ahí manda el mismo origen). */
export function currentServer(): ServerConfig {
  return readServer(browserStorage())
}

export function saveServer(cfg: ServerConfig): void {
  const s = browserStorage()
  if (s) writeServer(s, cfg)
}
