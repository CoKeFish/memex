// «Guardados»: enlaces y notas para revisar después. Lo que se comparte desde otra app del celular
// (o se anota a mano) se manda al servidor y queda registrado solo. Si no hay conexión con el PC,
// espera en una cola en el dispositivo (se ve en la lista como «esperando») y se envía al volver.
// Sin temas ni asuntos, a propósito.
import { useSyncExternalStore } from "react"
import { ApiError, apiDelete, apiGet, apiPost } from "@/lib/api"
import { conPlazo, PlazoVencido } from "@/lib/cache-respuestas"
import { conexionActual, marcarFallo, sinConexionReciente } from "@/lib/conexion"

export type EstadoGuardado = "por_revisar" | "visto"
export type OrigenGuardado = "app" | "compartir" | "nota"

export interface Guardado {
  id: number
  url: string | null
  /** La nota que acompañaba al enlace, o la nota entera si no hay enlace. */
  texto: string
  titulo: string
  sitio: string
  descripcion: string
  estado: EstadoGuardado
  creado: string
}

export interface ListaGuardados {
  items: Guardado[]
  porRevisar: number
  vistos: number
}

interface FilaApi {
  id: number
  url: string | null
  texto: string
  titulo: string
  sitio: string
  descripcion: string
  estado: EstadoGuardado
  created_at: string
}

function aGuardado(f: FilaApi): Guardado {
  return {
    id: f.id,
    url: f.url,
    texto: f.texto,
    titulo: f.titulo,
    sitio: f.sitio,
    descripcion: f.descripcion,
    estado: f.estado,
    creado: f.created_at,
  }
}

export async function fetchGuardados(estado: EstadoGuardado, q: string): Promise<ListaGuardados> {
  const params = new URLSearchParams({ estado })
  if (q.trim()) params.set("q", q.trim())
  const r = await apiGet<{ items: FilaApi[]; por_revisar: number; visto: number }>(`/guardados?${params}`)
  return { items: r.items.map(aGuardado), porRevisar: r.por_revisar, vistos: r.visto }
}

export async function marcarGuardado(id: number, estado: EstadoGuardado): Promise<void> {
  await apiPost(`/guardados/${id}/estado`, { estado })
}

export async function borrarGuardado(id: number): Promise<void> {
  await apiDelete(`/guardados/${id}`)
}

/** Lo que se muestra como nombre de un guardado: el título de la página; si no se pudo leer, la
 * nota; si tampoco, el enlace sin el protocolo. */
export function nombreDe(g: Pick<Guardado, "titulo" | "texto" | "url">): string {
  if (g.titulo.trim()) return g.titulo.trim()
  if (g.texto.trim()) return g.texto.trim()
  return (g.url ?? "").replace(/^https?:\/\/(www\.)?/i, "")
}

// ---- Guardar, con cola para cuando no hay conexión ----------------------------------------------

export interface PorGuardar {
  texto: string
  titulo: string
  origen: OrigenGuardado
}

/** Algo que no alcanzó al servidor y espera en el dispositivo. */
export interface EnEspera extends PorGuardar {
  id: string
  /** Cuándo se quiso guardar (ISO); "" en lo que quedó de antes de que la cola lo anotara. */
  desde: string
}

export type Resultado = "guardado" | "repetido" | "en_cola"

const CLAVE_COLA = "memex:guardados:cola"
const TOPE_COLA = 200
/** Cuánto se espera al servidor antes de dejar el guardado en la cola. Con el PC apagado la
 * petición no falla sola: sin plazo, «Guardar» se quedaba pensando. */
export const PLAZO_ENVIO_MS = 10_000

type Almacen = Pick<Storage, "getItem" | "setItem">
type Enviar = (p: PorGuardar) => Promise<{ nuevo: boolean }>

/** Con qué se guarda: dónde vive la cola, cómo se envía y cuánto se espera. Las pantallas usan lo
 * real (`guardar`, `enviarCola`); las pruebas traen lo suyo. */
export interface Medios {
  almacen: Almacen
  enviar: Enviar
  plazoMs: number
}

const ORIGENES: readonly OrigenGuardado[] = ["app", "compartir", "nota"]

function aEnEspera(x: unknown): EnEspera | null {
  if (typeof x !== "object" || x === null) return null
  const o = x as Partial<EnEspera>
  if (typeof o.texto !== "string") return null
  const titulo = typeof o.titulo === "string" ? o.titulo : ""
  return {
    texto: o.texto,
    titulo,
    origen: ORIGENES.includes(o.origen as OrigenGuardado) ? (o.origen as OrigenGuardado) : "app",
    // Lo que esperaba desde antes de que la cola llevara id se identifica por su contenido.
    id: typeof o.id === "string" && o.id ? o.id : `${o.texto}\n${titulo}`,
    desde: typeof o.desde === "string" ? o.desde : "",
  }
}

function interpretar(crudo: string | null): EnEspera[] {
  try {
    const lista = JSON.parse(crudo ?? "[]") as unknown
    if (!Array.isArray(lista)) return []
    return lista.map(aEnEspera).filter((x): x is EnEspera => x !== null)
  } catch {
    return []
  }
}

export function leerCola(almacen: Almacen): EnEspera[] {
  try {
    return interpretar(almacen.getItem(CLAVE_COLA))
  } catch {
    return []
  }
}

const oyentes = new Set<() => void>()

function escribirCola(almacen: Almacen, cola: EnEspera[]): void {
  try {
    almacen.setItem(CLAVE_COLA, JSON.stringify(cola.slice(-TOPE_COLA)))
  } catch {
    // sin almacenamiento: lo que no se pudo enviar se pierde; el aviso ya dijo que no hay conexión
  }
  for (const o of oyentes) o()
}

/** Deja algo esperando. Lo mismo dos veces es uno solo (el servidor igual lo juntaría). */
function encolar(almacen: Almacen, p: PorGuardar): EnEspera {
  const cola = leerCola(almacen)
  const igual = cola.find((x) => x.texto === p.texto && x.titulo === p.titulo)
  if (igual) return igual
  const nuevo: EnEspera = {
    texto: p.texto,
    titulo: p.titulo,
    origen: p.origen,
    id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`,
    desde: new Date().toISOString(),
  }
  escribirCola(almacen, [...cola, nuevo])
  return nuevo
}

/** Saca algo de la cola: ya entró, el servidor lo rechazó o la persona lo borró antes de enviarse. */
export function quitarDeCola(id: string, almacen: Almacen = localStorage): void {
  const cola = leerCola(almacen)
  const resto = cola.filter((x) => x.id !== id)
  if (resto.length !== cola.length) escribirCola(almacen, resto)
}

/** Un intento contra el servidor, con plazo. Vencido el plazo la petición sigue viva (el fetch del
 * celular no se puede cancelar): si al final sí entra, `alLlegarTarde` avisa para sacarla de la
 * cola, porque reenviarla duplicaría una nota. */
function intentar(p: PorGuardar, m: Medios, alLlegarTarde: () => void): Promise<{ nuevo: boolean }> {
  const envio = m.enviar({ texto: p.texto, titulo: p.titulo, origen: p.origen })
  return conPlazo(envio, m.plazoMs).catch((e: unknown) => {
    if (e instanceof PlazoVencido) void envio.then(alLlegarTarde, () => {})
    throw e
  })
}

/** Guarda en el servidor. Si no se llega (sin red, el PC apagado, plazo vencido) queda en la cola
 * del dispositivo; con `sinEsperar` (ya se sabe que no hay conexión) va directo a la cola. Un
 * error del servidor (p. ej. no había nada que guardar) sí se propaga: reintentar no lo arregla. */
export async function guardarCon(p: PorGuardar, m: Medios, sinEsperar = false): Promise<Resultado> {
  if (sinEsperar) {
    encolar(m.almacen, p)
    return "en_cola"
  }
  // El aviso de «llegó tarde» puede dispararse antes o después de encolar: cubre los dos órdenes.
  const tarde: { llego: boolean; enEspera: EnEspera | null } = { llego: false, enEspera: null }
  try {
    const r = await intentar(p, m, () => {
      tarde.llego = true
      if (tarde.enEspera) quitarDeCola(tarde.enEspera.id, m.almacen)
    })
    return r.nuevo ? "guardado" : "repetido"
  } catch (e) {
    if (e instanceof ApiError) throw e
    if (tarde.llego) return "guardado"
    tarde.enEspera = encolar(m.almacen, p)
    return "en_cola"
  }
}

/** Envía lo que quedó esperando, del más viejo al más nuevo. Devuelve cuántos entraron; lo que el
 * servidor rechaza se descarta (no va a entrar nunca) y, si sigue sin conexión, el resto se queda
 * para la próxima. Lo que llega a la cola mientras tanto también sale; lo que se borró, no. */
export async function enviarColaCon(m: Medios): Promise<number> {
  const probados = new Set<string>()
  let enviados = 0
  for (;;) {
    const item = leerCola(m.almacen).find((x) => !probados.has(x.id))
    if (!item) return enviados
    probados.add(item.id)
    const quitar = () => quitarDeCola(item.id, m.almacen)
    try {
      await intentar(item, m, quitar)
      enviados++
      quitar()
    } catch (e) {
      if (!(e instanceof ApiError)) return enviados
      quitar()
    }
  }
}

// ---- Lo real: el servidor, el almacenamiento del dispositivo y lo que se sabe de la conexión ----

function reales(): Medios {
  return {
    almacen: localStorage,
    enviar: (p) => apiPost<{ nuevo: boolean }>("/guardados", p),
    plazoMs: PLAZO_ENVIO_MS,
  }
}

/** Guarda. Si hace un momento ya se vio que el PC no contesta, no se vuelve a esperar: queda en
 * la cola al instante y se envía cuando vuelva la conexión. */
export async function guardar(p: PorGuardar): Promise<Resultado> {
  const sinEsperar = conexionActual().sinConexion || sinConexionReciente()
  const r = await guardarCon(p, reales(), sinEsperar)
  // Que las lecturas que siguen muestren la copia guardada sin esperar otra vez al servidor.
  if (r === "en_cola" && !sinEsperar) marcarFallo()
  return r
}

let enviando = false

/** Envía la cola del dispositivo. Un envío a la vez: si ya hay uno andando, este no hace nada. */
export async function enviarCola(): Promise<number> {
  if (enviando) return 0
  enviando = true
  try {
    return await enviarColaCon(reales())
  } finally {
    enviando = false
  }
}

// ---- Lo que espera, para mostrarlo en la lista --------------------------------------------------

let crudoVisto: string | null | undefined
let colaVista: EnEspera[] = []

function colaActual(): EnEspera[] {
  let crudo: string | null = null
  try {
    crudo = localStorage.getItem(CLAVE_COLA)
  } catch {
    // sin almacenamiento no hay cola
  }
  if (crudo !== crudoVisto) {
    crudoVisto = crudo
    colaVista = interpretar(crudo)
  }
  return colaVista
}

function suscribir(o: () => void): () => void {
  oyentes.add(o)
  return () => {
    oyentes.delete(o)
  }
}

/** Lo que espera en el dispositivo, al día: cambia cuando algo entra a la cola o sale de ella. */
export function useEnEspera(): EnEspera[] {
  return useSyncExternalStore(suscribir, colaActual, colaActual)
}

const ENLACE = /https?:\/\/[^\s<>"']+/i

/** Cómo se muestra algo que espera, sin el servidor: el enlace que traiga el texto y el nombre con
 * la misma regla que un guardado (el título; si no, la nota; si no, el enlace). */
export function vistaDeEspera(e: Pick<EnEspera, "texto" | "titulo">): { url: string | null; nombre: string } {
  const url = ENLACE.exec(e.texto)?.[0] ?? null
  const nota = (url ? e.texto.replace(url, " ") : e.texto).replace(/\s+/g, " ").trim()
  return { url, nombre: nombreDe({ titulo: e.titulo, texto: nota, url }) }
}

/** Lo que espera y coincide con la búsqueda (la misma caja que filtra la lista del servidor). */
export function buscarEnEspera(cola: EnEspera[], q: string): EnEspera[] {
  const aguja = q.trim().toLowerCase()
  if (!aguja) return cola
  return cola.filter((e) => `${e.titulo} ${e.texto}`.toLowerCase().includes(aguja))
}
