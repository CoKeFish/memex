// Escrituras propias del cliente de uso diario: el «Anotar» (alta rápida de tarea o evento) y las
// correcciones de los menús contextuales (fecha, hora, nombre, borrar). Las lecturas y el resto de
// las acciones (completar, «ya lo pagué», avisos) reusan `@/data/*`.
import { apiDelete, apiGet, apiGetBlob, apiPatch, apiPost } from "@/lib/api"
import { toTarea, type Tarea, type TareaPriority } from "@/data/tareas"
import type { EnlaceUtil } from "@/types/domain"

export interface NuevaTarea {
  title: string
  dueOn: string | null
  priority: TareaPriority
  /** Un preparativo: la tarea es PARA este evento (sin fecha, vence ese día). */
  eventoId?: number | null
  /** Cuándo avisarla respecto al evento. */
  momento?: string | null
}

export async function crearTarea(t: NuevaTarea): Promise<{ tarea: Tarea; yaExistia: boolean }> {
  const r = await apiPost<{ tarea: Parameters<typeof toTarea>[0]; deduped: boolean }>("/tareas", {
    title: t.title,
    due_on: t.dueOn,
    priority: t.priority,
    evento_id: t.eventoId ?? null,
    momento: t.momento ?? null,
  })
  return { tarea: toTarea(r.tarea), yaExistia: r.deduped }
}

/** Corrige una tarea. `null` en `dueOn`, `asuntoId`, `eventoId` o `momento` LIMPIA; lo que no se
 * pasa no se toca. */
export async function corregirTarea(
  id: number,
  c: {
    title?: string
    dueOn?: string | null
    priority?: TareaPriority
    asuntoId?: number | null
    eventoId?: number | null
    momento?: string | null
  },
): Promise<Tarea> {
  const body: Record<string, unknown> = {}
  if (c.title !== undefined) body.title = c.title
  if (c.dueOn !== undefined) body.due_on = c.dueOn
  if (c.priority !== undefined) body.priority = c.priority
  if (c.asuntoId !== undefined) body.asunto_id = c.asuntoId
  if (c.eventoId !== undefined) body.evento_id = c.eventoId
  if (c.momento !== undefined) body.momento = c.momento
  return toTarea(await apiPatch<Parameters<typeof toTarea>[0]>(`/tareas/${id}`, body))
}

/** Corrige un evento: `instancia` = solo esa ocurrencia de una serie; `serie` = toda la serie. */
export async function corregirEvento(
  id: number,
  c: { title?: string; startTime?: string | null; endTime?: string | null; instancia?: string; serie?: boolean },
): Promise<void> {
  const body: Record<string, unknown> = {}
  if (c.title !== undefined) body.title = c.title
  if (c.startTime) body.start_time = c.startTime
  if (c.endTime) body.end_time = c.endTime
  if (c.instancia) body.instance = c.instancia
  if (c.serie) body.serie = true
  await apiPatch(`/calendar/events/${id}`, body)
}

/** «Es el mismo que…»: une dos eventos en uno con las fuentes de los dos. */
export async function fusionarEventos(id: number, otroId: number): Promise<void> {
  await apiPost(`/calendar/events/${id}/fusionar`, { otro_id: otroId })
}

/** La palabra de la persona: `confirmado` pone el evento en su agenda; `anuncio` lo deja como
 * convocatoria. Nada automático lo vuelve a cambiar. */
export async function ponerEstadoEvento(id: number, estado: "confirmado" | "anuncio"): Promise<void> {
  await apiPost(`/calendar/events/${id}/estado`, { estado })
}

/** Borra el evento (o la serie), o con `instancia` cancela solo ese día. */
export async function borrarEvento(id: number, c: { instancia?: string; serie?: boolean } = {}): Promise<void> {
  const qs = new URLSearchParams()
  if (c.instancia) qs.set("instance", c.instancia)
  if (c.serie) qs.set("serie", "true")
  await apiDelete(`/calendar/events/${id}${qs.size ? `?${qs.toString()}` : ""}`)
}

export type Repeticion = "daily" | "weekly" | "monthly" | "yearly"

export interface NuevoEvento {
  title: string
  startsOn: string
  startTime: string | null
  endTime: string | null
  location: string
  every: Repeticion | null
}

export interface EventoCreado {
  id: number | null
  title: string
  repeticion: string | null
  posibleDuplicado: boolean
}

export async function crearEvento(e: NuevoEvento): Promise<EventoCreado> {
  const r = await apiPost<{
    consolidated_id: number | null
    title: string
    recurrence_human: string | null
    possible_duplicate: boolean
  }>("/calendar/events", {
    title: e.title,
    starts_on: e.startsOn,
    start_time: e.startTime,
    end_time: e.endTime,
    location: e.location,
    every: e.every,
  })
  return {
    id: r.consolidated_id,
    title: r.title,
    repeticion: r.recurrence_human,
    posibleDuplicado: r.possible_duplicate,
  }
}

export interface Origen {
  id: number
  fuente: string
  asunto: string
  remitente: string
  fecha: string
  /** El mensaje en su servicio (Gmail: el correo exacto); null si solo se ve dentro de memex. */
  urlExterna: string | null
}

/** De dónde salió algo: los mensajes de `ids` en palabras, con su enlace cuando existe. */
export async function fetchOrigen(ids: number[]): Promise<Origen[]> {
  const r = await apiGet<
    { id: number; fuente: string; asunto: string; remitente: string; fecha: string; url_externa: string | null }[]
  >(`/inbox/origen?ids=${ids.join(",")}`)
  return r.map((o) => ({ ...o, urlExterna: o.url_externa }))
}

/** Lo que el asistente consultó, para dibujarlo con la vista de la app (`assistant/vistas.py`). */
export type VistaAsistente =
  | { tipo: "agenda"; desde: string | null; hasta: string | null }
  | {
      tipo: "tareas"
      vencidas: boolean
      hasta: string | null
      asunto: string | null
      q: string | null
      estado: "completada" | "all" | null
    }
  | {
      tipo: "movimientos"
      desde: string | null
      hasta: string | null
      q: string | null
      categoria: string | null
      direccion: string | null
    }
  | { tipo: "pagos_pendientes" }
  | { tipo: "asunto"; id: number }

export interface MensajeAsistente {
  texto: string
  botones: { etiqueta: string; accion: string }[]
  vistas?: VistaAsistente[]
}

/** Un turno con el asistente (el mismo del bot de Telegram): texto y/o nota de voz. */
/** `contexto`: lo que el usuario tiene en pantalla (el micrófono flotante lo manda). */
/** Un Blob a base64 (sin el prefijo `data:`). */
export function aBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result).replace(/^data:[^,]*,/, ""))
    r.onerror = () => reject(r.error ?? new Error("no se pudo leer el archivo"))
    r.readAsDataURL(blob)
  })
}

export async function enviarAlAsistente(texto: string, audio?: Blob, contexto = ""): Promise<MensajeAsistente[]> {
  if (audio) {
    const r = await apiPost<{ mensajes: MensajeAsistente[] }>("/asistente/voz", {
      audio_b64: await aBase64(audio),
      tipo: audio.type || "audio/webm",
      texto,
      contexto,
    })
    return r.mensajes
  }
  const r = await apiPost<{ mensajes: MensajeAsistente[] }>("/asistente/escrito", { texto, contexto })
  return r.mensajes
}

/** Una o varias fotos con un texto opcional: un solo turno (el asistente las lee juntas). */
export async function enviarFotosAlAsistente(fotos: Blob[], texto: string, contexto = ""): Promise<MensajeAsistente[]> {
  const imagenes = await Promise.all(
    fotos.map(async (f) => ({ b64: await aBase64(f), tipo: f.type || "image/jpeg" })),
  )
  const r = await apiPost<{ mensajes: MensajeAsistente[] }>("/asistente/fotos", { imagenes, texto, contexto })
  return r.mensajes
}

/** Una conversación guardada con el asistente. */
export interface ConversacionGuardada {
  id: number
  titulo: string
  /** Intercambios (lo que se le dijo + lo que contestó). */
  turnos: number
  /** Última actividad (ISO). */
  ultima: string
  /** Es la conversación en la que está el chat ahora. */
  actual: boolean
}

export async function conversacionesAsistente(): Promise<ConversacionGuardada[]> {
  const r = await apiGet<{ conversaciones: ConversacionGuardada[] }>("/asistente/conversaciones")
  return r.conversaciones
}

/** Un mensaje de una conversación guardada, para volver a pintarla. */
export interface MensajeGuardado {
  de: "yo" | "memex"
  texto: string
  cuando: string
  fotos: number
  voz: boolean
}

export async function mensajesDeConversacion(id: number): Promise<MensajeGuardado[]> {
  const r = await apiGet<{ mensajes: MensajeGuardado[] }>(`/asistente/conversaciones/${id}`)
  return r.mensajes
}

/** El botón apretado en una propuesta del asistente (Confirmar / Cancelar). */
export async function accionAsistente(accion: string): Promise<MensajeAsistente[]> {
  const r = await apiPost<{ mensajes: MensajeAsistente[] }>("/asistente/accion", { accion })
  return r.mensajes
}

// ---- Documentos de algo (un vuelo, un asunto) --------------------------------------------------

export interface DocCodigo {
  tipo: string
  valor: string
}

export interface DocAdjunto {
  id: number
  filename: string
  contentType: string
  sizeBytes: number
  paginas: number | null
}

export interface DocRelacionado {
  id: number
  fuente: string
  asunto: string
  remitente: string
  fecha: string
  urlExterna: string | null
  codigos: DocCodigo[]
  /** Los enlaces del mensaje que sirven (reunión, inscripción, página del evento). */
  enlaces: EnlaceUtil[]
  adjuntos: DocAdjunto[]
  esDocumento: boolean
}

export interface DocLectura {
  id: number
  asunto: string
  remitente: string
  fecha: string
  texto: string
  codigos: DocCodigo[]
}

/** Los mensajes de algo con sus códigos (reserva, tiquete), enlaces y adjuntos: documentos
 * primero. `titulo` = el nombre de ese algo: de un boletín solo se dan los enlaces de su mención. */
export async function fetchDocumentos(ids: number[], titulo?: string): Promise<DocRelacionado[]> {
  const qs = new URLSearchParams({ ids: ids.join(",") })
  if (titulo) qs.set("titulo", titulo.slice(0, 300))
  const r = await apiGet<
    {
      id: number
      fuente: string
      asunto: string
      remitente: string
      fecha: string
      url_externa: string | null
      codigos: DocCodigo[]
      enlaces?: EnlaceUtil[]
      adjuntos: { id: number; filename: string; content_type: string; size_bytes: number; paginas: number | null }[]
      es_documento: boolean
    }[]
  >(`/documentos/relacionados?${qs.toString()}`)
  return r.map((d) => ({
    id: d.id,
    fuente: d.fuente,
    asunto: d.asunto,
    remitente: d.remitente,
    fecha: d.fecha,
    urlExterna: d.url_externa,
    codigos: d.codigos,
    enlaces: d.enlaces ?? [],
    adjuntos: d.adjuntos.map((a) => ({
      id: a.id,
      filename: a.filename,
      contentType: a.content_type,
      sizeBytes: a.size_bytes,
      paginas: a.paginas,
    })),
    esDocumento: d.es_documento,
  }))
}

export async function fetchLectura(id: number): Promise<DocLectura> {
  return apiGet<DocLectura>(`/documentos/lectura/${id}`)
}

/** Un adjunto (o una página de un PDF, como imagen) para verlo en la app: la petición lleva la
 * sesión, así que se baja y se muestra desde memoria. */
export async function urlDeAdjunto(id: number, pagina?: number): Promise<string> {
  const blob = await apiGetBlob(pagina ? `/media/${id}/pagina/${pagina}` : `/media/${id}`)
  return URL.createObjectURL(blob)
}

/** Sube un documento (el tiquete en PDF, la reserva) y lo deja en el asunto. */
export async function subirDocumento(archivo: File, asuntoId: number | null): Promise<void> {
  await apiPost("/documentos/b64", {
    nombre: archivo.name || "documento",
    datos_b64: await aBase64(archivo),
    asunto_id: asuntoId,
  })
}
