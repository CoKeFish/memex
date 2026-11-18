// Lógica pura del mapa (/mapa): rango por preset, recorrido de un día como lista de puntos,
// encuadre y estilos. Sin React ni Leaflet: se prueba solo.
import type { GeoMapDay, GeoMapShape, GeoMapStop } from "@/data/geo"
import { decodePolyline } from "@/lib/transport"

export type MapPreset = "pasado" | "futuro" | "ambos"
export type MapFilter = "mios" | "todo"
export type LatLng = [number, number]

export const PRESETS: { id: MapPreset; label: string }[] = [
  { id: "futuro", label: "Próximos 30 días" },
  { id: "pasado", label: "Últimos 30 días" },
  { id: "ambos", label: "Ambos" },
]

export const FILTERS: { id: MapFilter; label: string; hint: string }[] = [
  { id: "mios", label: "Mis eventos", hint: "confirmados y provisionales" },
  { id: "todo", label: "Todo", hint: "también anuncios y convocatorias" },
]

/** Suma `n` días a una fecha ISO (YYYY-MM-DD) sin tocar zonas horarias. */
export function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number)
  const t = Date.UTC(y, m - 1, d) + n * 86_400_000
  return new Date(t).toISOString().slice(0, 10)
}

/** `[from, to]` del preset, relativo a `today` (ISO). */
export function presetRange(preset: MapPreset, today: string): { from: string; to: string } {
  if (preset === "pasado") return { from: addDays(today, -30), to: today }
  if (preset === "futuro") return { from: today, to: addDays(today, 30) }
  return { from: addDays(today, -30), to: addDays(today, 30) }
}

export function isPastDay(dateIso: string, todayIso: string): boolean {
  return dateIso < todayIso
}

/** Un anuncio no es un compromiso de la persona: «Mis eventos» lo deja afuera. */
export function filterDays(days: GeoMapDay[], filter: MapFilter): GeoMapDay[] {
  if (filter === "todo") return days
  return days
    .map((d) => ({ ...d, stops: d.stops.filter((s) => s.commitment !== "anuncio") }))
    .filter((d) => d.stops.length > 0)
}

/**
 * El recorrido del día como puntos consecutivos: dos paradas seguidas en el MISMO lugar son un
 * solo punto (no hay viaje); las ciudades/países quedan afuera salvo que se pida (una línea hasta
 * «Lima» tapa el mapa de la ciudad).
 */
export function dayPath(day: GeoMapDay, includeCoarse: boolean): LatLng[] {
  const out: LatLng[] = []
  let lastPlace: number | null = null
  for (const s of day.stops) {
    if (s.coarse && !includeCoarse) continue
    if (s.placeId === lastPlace) continue
    out.push([s.lat, s.lng])
    lastPlace = s.placeId
  }
  return out
}

export interface DaySegment {
  from: GeoMapStop
  to: GeoMapStop
}

/** Los tramos del recorrido del día: paradas consecutivas en lugares distintos (mismas reglas que
 * `dayPath`: ciudades/países afuera salvo que se pidan). */
export function daySegments(day: GeoMapDay, includeCoarse: boolean): DaySegment[] {
  const out: DaySegment[] = []
  let prev: GeoMapStop | null = null
  for (const s of day.stops) {
    if (s.coarse && !includeCoarse) continue
    if (prev && prev.placeId !== s.placeId) out.push({ from: prev, to: s })
    prev = s
  }
  return out
}

export function shapeKey(seg: DaySegment): string {
  return `${seg.from.placeId}-${seg.to.placeId}`
}

export type SegmentKind = GeoMapShape["kind"]

/** Los puntos a dibujar para un tramo: la ruta por calles si el servidor la trajo; si no, la recta
 * (y el `kind` dice por qué: vuelo a propósito, ciudad/país, sin ruta o todavía pendiente). */
export function segmentPath(seg: DaySegment, shapes: Record<string, GeoMapShape>): { kind: SegmentKind; path: LatLng[] } {
  const shape = shapes[shapeKey(seg)]
  if (shape?.kind === "ruta" && shape.polyline) {
    const path = decodePolyline(shape.polyline)
    if (path.length >= 2) return { kind: "ruta", path }
  }
  return {
    kind: shape?.kind ?? "pendiente",
    path: [
      [seg.from.lat, seg.from.lng],
      [seg.to.lat, seg.to.lng],
    ],
  }
}

/** Caja `[[minLat, minLng], [maxLat, maxLng]]` o null si no hay puntos. */
export function boundsOf(points: LatLng[]): [LatLng, LatLng] | null {
  if (points.length === 0) return null
  let minLat = points[0][0]
  let maxLat = points[0][0]
  let minLng = points[0][1]
  let maxLng = points[0][1]
  for (const [lat, lng] of points) {
    if (lat < minLat) minLat = lat
    if (lat > maxLat) maxLat = lat
    if (lng < minLng) minLng = lng
    if (lng > maxLng) maxLng = lng
  }
  return [
    [minLat, minLng],
    [maxLat, maxLng],
  ]
}

/** Colores de recorrido (uno por día, cíclicos). Hex: Leaflet no entiende las variables CSS. */
const DAY_COLORS = ["#c9842b", "#2f7fb8", "#2e9a5c", "#8a4fc9", "#2b9d9a", "#d0603a", "#b8438a"]

export function dayColor(index: number): string {
  return DAY_COLORS[((index % DAY_COLORS.length) + DAY_COLORS.length) % DAY_COLORS.length]
}

/** Radio del marcador según cuántas veces se va a ese lugar (crece suave, con tope). */
export function visitRadius(visits: number): number {
  return Math.min(6 + Math.sqrt(Math.max(visits, 0)) * 2.5, 16)
}

export function hhmm(t: string | null): string {
  return t ? t.slice(0, 5) : ""
}

export function stopLabel(s: GeoMapStop): string {
  const when = s.startTime ? `${hhmm(s.startTime)}${s.endTime ? `–${hhmm(s.endTime)}` : ""}` : "todo el día"
  return `${when} · ${s.title}`
}

export function dayLabel(iso: string): string {
  const d = new Date(`${iso}T12:00:00`)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString("es-CO", { weekday: "long", day: "numeric", month: "long" })
}
