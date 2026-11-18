// Lógica pura del plan del día (tramos): decodificar el trazado, formatear tiempos y la línea
// «salir a las» que comparten /calendario (agenda) y /mapa. Sin React: se prueba sola.
import type { TransportLeg } from "@/data/transport"
import type { LatLng } from "@/lib/mapa"

export const MODE_LABEL: Record<string, string> = {
  uber: "carro",
  transit: "bus",
  a_pie: "a pie",
  vuelo: "aeropuerto",
}

export const STATUS_LABEL: Record<string, string> = {
  ok: "llegás",
  justo: "justo",
  no_llega: "no llegás",
  sin_datos: "sin datos",
  pasado: "ya pasó",
}

/** Decodifica una polyline de Google (precisión 1e-5) a pares [lat, lng]. */
export function decodePolyline(encoded: string): LatLng[] {
  const out: LatLng[] = []
  let index = 0
  let lat = 0
  let lng = 0
  while (index < encoded.length) {
    for (const which of ["lat", "lng"] as const) {
      let shift = 0
      let result = 0
      let byte: number
      do {
        byte = encoded.charCodeAt(index++) - 63
        result |= (byte & 0x1f) << shift
        shift += 5
      } while (byte >= 0x20)
      const delta = result & 1 ? ~(result >> 1) : result >> 1
      if (which === "lat") lat += delta
      else lng += delta
    }
    out.push([lat / 1e5, lng / 1e5])
  }
  return out
}

/** «45 min» / «1 h 05». */
export function fmtMin(seconds: number): string {
  const m = Math.round(seconds / 60)
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  const rest = m % 60
  return rest === 0 ? `${h} h` : `${h} h ${String(rest).padStart(2, "0")}`
}

/** HH:MM de un ISO que YA viene en hora local del servidor (no se reinterpreta con la zona del navegador). */
export function hhmmIso(iso: string | null): string {
  return iso ? iso.slice(11, 16) : "--:--"
}

export function legKey(leg: Pick<TransportLeg, "eventId" | "date">): string {
  return `${leg.eventId}-${leg.date}`
}

/** Mapa (eventId-fecha) → tramo, para colgar cada tramo de su evento en la agenda. */
export function legsByEvent(legs: TransportLeg[]): Map<string, TransportLeg> {
  return new Map(legs.map((l) => [legKey(l), l]))
}

export function originLabel(leg: TransportLeg): string {
  if (leg.originKind === "casa") return "desde casa"
  if (leg.originKind === "anterior") return `desde ${leg.origin?.title ? `«${leg.origin.title}»` : (leg.origin?.name ?? "el anterior")}`
  return "sin origen"
}

/** La frase corta del tramo: qué hacer y cuánto tarda cada opción. */
export function legLine(leg: TransportLeg): string {
  switch (leg.kind) {
    case "mismo_lugar":
      return "mismo lugar que el anterior"
    case "grueso":
      return "ciudad/país: sin tramo"
    case "sin_origen":
      return "sin origen (falta el ancla «casa»)"
    case "sin_ruta":
      return "sin ruta"
    case "vuelo":
      return `estar en el aeropuerto a las ${hhmmIso(leg.leaveAt)}`
    default: {
      if (Object.keys(leg.modes).length === 0) return leg.status === "pasado" ? "ya pasó" : "sin datos del viaje"
      const parts = Object.entries(leg.modes).map(([mode, est]) => {
        const extra = est.summary ? ` (${est.summary})` : ""
        const salir = mode === leg.recommendedMode ? "" : ` · salir ${hhmmIso(est.leaveAt)}`
        return `${MODE_LABEL[mode] ?? mode} ${fmtMin(est.durationS)}${extra}${salir}`
      })
      const rec = leg.recommendedMode ? ` en ${MODE_LABEL[leg.recommendedMode] ?? leg.recommendedMode}` : ""
      return `salir ${hhmmIso(leg.leaveAt)}${rec} ${originLabel(leg)} · ${parts.join(" / ")}`
    }
  }
}

export type LegTone = "ok" | "review" | "error" | "muted"

export function legTone(leg: Pick<TransportLeg, "status" | "kind">): LegTone {
  if (leg.status === "no_llega") return "error"
  if (leg.status === "justo") return "review"
  if (leg.status === "pasado" || leg.status === "sin_datos") return "muted"
  return "ok"
}

/** Trazados de un tramo para el mapa: uno por modo con polyline (el recomendado va primero). */
export function legPaths(leg: TransportLeg): { mode: string; path: LatLng[]; recommended: boolean }[] {
  const out: { mode: string; path: LatLng[]; recommended: boolean }[] = []
  for (const [mode, est] of Object.entries(leg.modes)) {
    if (!est.polyline) continue
    out.push({ mode, path: decodePolyline(est.polyline), recommended: mode === leg.recommendedMode })
  }
  out.sort((a, b) => Number(b.recommended) - Number(a.recommended))
  return out
}
