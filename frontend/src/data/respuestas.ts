// Respuestas sugeridas (router /respuestas): los mensajes dirigidos a la persona que piden
// contestar, con lo que piden, el plazo y el borrador. Como los demás módulos de data/: funciones
// async + transform snake_case → camelCase.

import { apiGet, apiPost } from "@/lib/api"

/** Por dónde le llegó: en Para, en CC, en CCO, en un envío a muchos; en un chat privado, respondiéndole o nombrándolo. */
export type RespuestaVia = "directo" | "copia" | "oculta" | "grupo" | "privado" | "respuesta" | "mencion"
export type RespuestaEstado = "respondida" | "descartada" | "pendiente"

export interface Respuesta {
  id: number
  inboxId: number
  canal: "correo" | "chat"
  via: RespuestaVia
  de: string
  correo: string | null
  /** Asunto del correo o nombre del chat. */
  donde: string
  fuente: string
  recibido: string
  pide: string
  plazo: string | null
  urgencia: "alta" | "normal" | "baja"
  asunto: string
  borrador: string
  faltan: string[]
  /** Dónde quedó el borrador listo para enviar: `{ gmail: {...} }`, `{ outlook: {...} }`. */
  borradorEn: Record<string, unknown>
}

interface RespuestaRow {
  id: number
  inbox_id: number
  canal: "correo" | "chat"
  via: RespuestaVia
  de: string
  correo: string | null
  donde: string
  fuente: string
  recibido: string
  pide: string
  plazo: string | null
  urgencia: "alta" | "normal" | "baja"
  asunto: string
  borrador: string
  faltan: string[]
  borrador_en: Record<string, unknown>
}

export async function fetchRespuestas(): Promise<Respuesta[]> {
  const r = await apiGet<{ items: RespuestaRow[] }>("/respuestas")
  return r.items.map((x) => ({
    id: x.id,
    inboxId: x.inbox_id,
    canal: x.canal,
    via: x.via,
    de: x.de,
    correo: x.correo,
    donde: x.donde,
    fuente: x.fuente,
    recibido: x.recibido,
    pide: x.pide,
    plazo: x.plazo,
    urgencia: x.urgencia,
    asunto: x.asunto,
    borrador: x.borrador,
    faltan: x.faltan,
    borradorEn: x.borrador_en ?? {},
  }))
}

export async function setRespuestaEstado(id: number, status: RespuestaEstado): Promise<void> {
  await apiPost(`/respuestas/${id}/estado`, { status })
}
