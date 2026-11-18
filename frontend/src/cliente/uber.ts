// Pedir un Uber al lugar de un evento (puro). Es el enlace universal de Uber
// (`m.uber.com/ul/`): en el celular abre la app de Uber con el DESTINO ya puesto y el origen en la
// ubicación actual; la persona solo elige el tipo de viaje y confirma. Sin la app, abre la web de
// Uber. Pedir el viaje sin salir de memex exigiría la API de viajes de Uber (con aprobación de
// ellos); esto no la necesita.
import type { ConsolidatedEvent } from "@/types/domain"

export interface DestinoUber {
  lat: number
  lng: number
  nombre: string
  direccion: string
}

/** El destino de un evento, si tiene lugar EXACTO (con coordenadas; no una ciudad). */
export function destinoDeEvento(
  e: Pick<ConsolidatedEvent, "placeLat" | "placeLng" | "placeName" | "placeAddress" | "location" | "title">,
): DestinoUber | null {
  if (e.placeLat == null || e.placeLng == null) return null
  return {
    lat: e.placeLat,
    lng: e.placeLng,
    nombre: e.placeName || e.location || e.title,
    direccion: e.placeAddress || e.location || "",
  }
}

export function enlaceUber(d: DestinoUber): string {
  const p: [string, string][] = [
    ["action", "setPickup"],
    ["pickup", "my_location"],
    ["dropoff[latitude]", d.lat.toFixed(6)],
    ["dropoff[longitude]", d.lng.toFixed(6)],
    ["dropoff[nickname]", d.nombre],
  ]
  if (d.direccion) p.push(["dropoff[formatted_address]", d.direccion])
  return `https://m.uber.com/ul/?${p.map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&")}`
}
