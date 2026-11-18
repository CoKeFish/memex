// Geo (router /geo): lo que el mapa pinta — recorridos por día según el CALENDARIO (compromisos
// con lugar resuelto), los lugares del rango y las anclas (casa, universidad). No es GPS: cuando
// exista la app, la traza real se superpone a esto.
import { ApiError, apiGet } from "@/lib/api"

export interface GeoMapStop {
  eventId: number
  title: string
  startTime: string | null
  endTime: string | null
  location: string
  commitment: "confirmado" | "provisional" | "anuncio"
  placeId: number
  placeName: string
  placeAddress: string
  lat: number
  lng: number
  /** El lugar es una ciudad/país: se sabe dónde, no a qué sitio. */
  coarse: boolean
}

export interface GeoMapDay {
  date: string
  stops: GeoMapStop[]
}

export interface GeoMapPlace {
  id: number
  name: string
  address: string
  lat: number
  lng: number
  coarse: boolean
  /** 'ancla' = declarado por el dueño; 'geocode' = resuelto de un texto del calendario. */
  source: string
  /** Compromisos del rango en este lugar (0 para un ancla sin compromisos). */
  visits: number
}

/** Trazado de un tramo del recorrido (origen → destino): por calles, vuelo (recta a propósito),
 * recta (ciudad/país o sin ruta) o pendiente (aún no se pidió). */
export interface GeoMapShape {
  kind: "ruta" | "vuelo" | "recta" | "pendiente"
  polyline: string | null
}

export interface GeoMap {
  start: string
  end: string
  counts: Record<string, number>
  days: GeoMapDay[]
  places: GeoMapPlace[]
  /** clave «origenId-destinoId» → trazado. */
  shapes: Record<string, GeoMapShape>
}

interface GeoMapApi {
  start: string
  end: string
  counts: Record<string, number>
  days: {
    date: string
    stops: {
      event_id: number
      title: string
      start_time: string | null
      end_time: string | null
      location: string
      commitment: string
      place_id: number
      place_name: string
      place_address: string
      lat: number
      lng: number
      coarse: boolean
    }[]
  }[]
  places: {
    id: number
    name: string
    address: string
    lat: number
    lng: number
    coarse: boolean
    source: string
    visits: number
  }[]
  shapes?: Record<string, { kind: string; polyline: string | null }>
}

function toShapeKind(v: string): GeoMapShape["kind"] {
  return v === "ruta" || v === "vuelo" || v === "recta" ? v : "pendiente"
}

function toCommitment(v: string): GeoMapStop["commitment"] {
  return v === "confirmado" || v === "provisional" ? v : "anuncio"
}

export async function fetchGeoMap(from: string, to: string): Promise<GeoMap> {
  const qs = new URLSearchParams({ from, to })
  const raw = await apiGet<GeoMapApi>(`/geo/map?${qs.toString()}`)
  return {
    start: raw.start,
    end: raw.end,
    counts: raw.counts,
    days: raw.days.map((d) => ({
      date: d.date,
      stops: d.stops.map((s) => ({
        eventId: s.event_id,
        title: s.title,
        startTime: s.start_time,
        endTime: s.end_time,
        location: s.location,
        commitment: toCommitment(s.commitment),
        placeId: s.place_id,
        placeName: s.place_name,
        placeAddress: s.place_address,
        lat: s.lat,
        lng: s.lng,
        coarse: s.coarse,
      })),
    })),
    places: raw.places.map((p) => ({
      id: p.id,
      name: p.name,
      address: p.address,
      lat: p.lat,
      lng: p.lng,
      coarse: p.coarse,
      source: p.source,
      visits: p.visits,
    })),
    shapes: Object.fromEntries(
      Object.entries(raw.shapes ?? {}).map(([k, s]) => [
        k,
        { kind: toShapeKind(s.kind), polyline: s.polyline ?? null },
      ]),
    ),
  }
}

/** La última ubicación que mandó el celular (null si nunca mandó). */
export interface Ubicacion {
  lat: number
  lng: number
  precisionM: number | null
  capturadaEn: string
}

export async function fetchUltimaUbicacion(): Promise<Ubicacion | null> {
  try {
    const r = await apiGet<{ lat: number; lng: number; accuracy_m: number | null; captured_at: string }>(
      "/gateway/location/latest",
    )
    return { lat: r.lat, lng: r.lng, precisionM: r.accuracy_m, capturadaEn: r.captured_at }
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null
    throw e
  }
}
