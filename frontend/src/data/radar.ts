// Radar (router /radar): lo que quizás te interese pero no está confirmado — anuncios con fecha
// próximos y ofertas de quien ya te escribe cosas relevantes. Nada de acá es un compromiso tuyo.
import { apiDelete, apiGet, apiPost } from "@/lib/api"

export interface RadarAnuncio {
  id: number
  title: string
  startsOn: string
  endsOn: string | null
  startTime: string | null
  endTime: string | null
  location: string | null
  description: string
  /** Quién lo anunció (remitentes de los correos de origen), si se sabe. */
  remitente: string | null
  inboxIds: number[]
}

export interface RadarOferta {
  inboxId: number
  occurredAt: string
  sender: string
  senderEmail: string
  subject: string
  snippet: string
  /** Por qué está acá: el gate lo marcó relevante, o el dominio ya te manda cosas relevantes. */
  motivo: string
  relevant: boolean
}

export interface Radar {
  anuncios: RadarAnuncio[]
  ofertas: RadarOferta[]
  dias: number
  diasOfertas: number
}

interface RadarApi {
  anuncios: {
    id: number
    title: string
    starts_on: string
    ends_on: string | null
    start_time: string | null
    end_time: string | null
    location: string | null
    description: string
    remitente: string | null
    inbox_ids: number[]
  }[]
  ofertas: {
    inbox_id: number
    occurred_at: string
    sender: string
    sender_email: string
    subject: string
    snippet: string
    motivo: string
    relevant: boolean
  }[]
  dias: number
  dias_ofertas: number
}

export async function fetchRadar(opts: { dias?: number; diasOfertas?: number } = {}): Promise<Radar> {
  const q = new URLSearchParams()
  if (opts.dias) q.set("dias", String(opts.dias))
  if (opts.diasOfertas) q.set("dias_ofertas", String(opts.diasOfertas))
  const r = await apiGet<RadarApi>(`/radar${q.size ? `?${q}` : ""}`)
  return {
    anuncios: r.anuncios.map((a) => ({
      id: a.id,
      title: a.title,
      startsOn: a.starts_on,
      endsOn: a.ends_on,
      startTime: a.start_time,
      endTime: a.end_time,
      location: a.location,
      description: a.description,
      remitente: a.remitente,
      inboxIds: a.inbox_ids,
    })),
    ofertas: r.ofertas.map((o) => ({
      inboxId: o.inbox_id,
      occurredAt: o.occurred_at,
      sender: o.sender,
      senderEmail: o.sender_email,
      subject: o.subject,
      snippet: o.snippet,
      motivo: o.motivo,
      relevant: o.relevant,
    })),
    dias: r.dias,
    diasOfertas: r.dias_ofertas,
  }
}

/** «Me interesa»: el anuncio pasa a provisional (entra a «Mis eventos»). */
export async function radarInteresa(consolidatedId: number): Promise<void> {
  await apiPost(`/radar/anuncios/${consolidatedId}/interesa`, {})
}

/** Esconde del radar; no borra nada. */
export async function radarDescartar(kind: "anuncio" | "oferta", itemId: number): Promise<void> {
  await apiPost(`/radar/${kind}/${itemId}/descartar`, {})
}

export async function radarRestaurar(kind: "anuncio" | "oferta", itemId: number): Promise<void> {
  await apiDelete(`/radar/${kind}/${itemId}/descartar`)
}
