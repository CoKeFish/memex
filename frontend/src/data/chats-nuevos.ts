// Grupos nuevos (router /chats-nuevos): grupos de Telegram o WhatsApp a los que entró la persona y
// que memex todavía no lee. Decidir: «cercano» (lo lee todo), «abierto» (solo si le hablan o le
// piden algo) o «no».

import { apiGet, apiPost } from "@/lib/api"

export type ChatDecision = "cercano" | "abierto" | "no"

export interface ChatNuevo {
  id: number
  plataforma: "telegram" | "whatsapp"
  nombre: string
  vistoAt: string
}

interface ChatNuevoRow {
  id: number
  plataforma: "telegram" | "whatsapp"
  chat_id: string
  nombre: string
  visto_at: string
}

export async function fetchChatsNuevos(): Promise<ChatNuevo[]> {
  const r = await apiGet<{ chats: ChatNuevoRow[] }>("/chats-nuevos")
  return r.chats.map((x) => ({ id: x.id, plataforma: x.plataforma, nombre: x.nombre, vistoAt: x.visto_at }))
}

/** Devuelve la frase para mostrar («Listo: registré …»). */
export async function decidirChat(id: number, decision: ChatDecision): Promise<string> {
  const r = await apiPost<{ mensaje: string }>(`/chats-nuevos/${id}/decision`, { decision })
  return r.mensaje
}
