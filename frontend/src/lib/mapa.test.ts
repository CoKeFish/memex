import { describe, expect, it } from "vitest"
import type { GeoMapDay, GeoMapStop } from "@/data/geo"
import {
  addDays,
  boundsOf,
  dayColor,
  dayPath,
  daySegments,
  segmentPath,
  shapeKey,
  filterDays,
  isPastDay,
  presetRange,
  stopLabel,
  visitRadius,
} from "./mapa"

function stop(over: Partial<GeoMapStop>): GeoMapStop {
  return {
    eventId: 1,
    title: "Clase",
    startTime: "08:00:00",
    endTime: null,
    location: "x",
    commitment: "confirmado",
    placeId: 1,
    placeName: "Universidad",
    placeAddress: "",
    lat: 4.63,
    lng: -74.06,
    coarse: false,
    ...over,
  }
}

describe("rango", () => {
  it("addDays no depende de la zona horaria", () => {
    expect(addDays("2026-10-14", 30)).toBe("2026-11-13")
    expect(addDays("2026-01-01", -1)).toBe("2025-12-31")
  })
  it("presetRange arma los tres rangos relativos a hoy", () => {
    expect(presetRange("futuro", "2026-10-14")).toEqual({ from: "2026-10-14", to: "2026-11-13" })
    expect(presetRange("pasado", "2026-10-14")).toEqual({ from: "2026-09-14", to: "2026-10-14" })
    expect(presetRange("ambos", "2026-10-14")).toEqual({ from: "2026-09-14", to: "2026-11-13" })
  })
  it("isPastDay compara por fecha", () => {
    expect(isPastDay("2026-10-13", "2026-10-14")).toBe(true)
    expect(isPastDay("2026-10-14", "2026-10-14")).toBe(false)
  })
})

describe("filterDays", () => {
  const days: GeoMapDay[] = [
    { date: "2026-10-15", stops: [stop({ commitment: "anuncio" })] },
    { date: "2026-10-16", stops: [stop({}), stop({ commitment: "anuncio", eventId: 2 })] },
  ]
  it("«Mis eventos» saca los anuncios y los días que quedan vacíos", () => {
    const out = filterDays(days, "mios")
    expect(out.map((d) => d.date)).toEqual(["2026-10-16"])
    expect(out[0].stops).toHaveLength(1)
  })
  it("«Todo» no toca nada", () => {
    expect(filterDays(days, "todo")).toBe(days)
  })
})

describe("dayPath", () => {
  const day: GeoMapDay = {
    date: "2026-10-15",
    stops: [
      stop({ placeId: 1, lat: 4.63, lng: -74.06 }),
      stop({ placeId: 1, lat: 4.63, lng: -74.06, eventId: 2 }), // mismo lugar seguido: no hay viaje
      stop({ placeId: 9, lat: -12.05, lng: -77.04, coarse: true, eventId: 3 }),
      stop({ placeId: 2, lat: 4.65, lng: -74.07, eventId: 4 }),
    ],
  }
  it("colapsa paradas seguidas en el mismo lugar y deja afuera las ciudades", () => {
    expect(dayPath(day, false)).toEqual([
      [4.63, -74.06],
      [4.65, -74.07],
    ])
  })
  it("incluye las ciudades si se pide", () => {
    expect(dayPath(day, true)).toHaveLength(3)
  })
})

describe("estilos y encuadre", () => {
  it("boundsOf devuelve la caja o null", () => {
    expect(boundsOf([])).toBeNull()
    expect(
      boundsOf([
        [4.6, -74.1],
        [4.7, -74.0],
        [4.65, -74.05],
      ]),
    ).toEqual([
      [4.6, -74.1],
      [4.7, -74.0],
    ])
  })
  it("dayColor cicla y visitRadius tiene tope", () => {
    expect(dayColor(0)).toBe(dayColor(7))
    expect(visitRadius(0)).toBe(6)
    expect(visitRadius(400)).toBe(16)
  })
  it("stopLabel muestra hora o «todo el día»", () => {
    expect(stopLabel(stop({ startTime: "08:00:00", endTime: "10:00:00" }))).toBe("08:00–10:00 · Clase")
    expect(stopLabel(stop({ startTime: null }))).toBe("todo el día · Clase")
  })
})

describe("tramos y trazados", () => {
  const day: GeoMapDay = {
    date: "2026-10-14",
    stops: [
      stop({ eventId: 1, placeId: 1, lat: 4.64, lng: -74.07 }),
      stop({ eventId: 2, placeId: 2, lat: 4.69, lng: -74.04 }),
      stop({ eventId: 3, placeId: 2, lat: 4.69, lng: -74.04 }),
      stop({ eventId: 4, placeId: 9, lat: -12.05, lng: -77.04, coarse: true }),
      stop({ eventId: 5, placeId: 1, lat: 4.64, lng: -74.07 }),
    ],
  }
  it("daySegments: pares consecutivos de lugares distintos, ciudades afuera salvo que se pidan", () => {
    expect(daySegments(day, false).map(shapeKey)).toEqual(["1-2", "2-1"])
    expect(daySegments(day, true).map(shapeKey)).toEqual(["1-2", "2-9", "9-1"])
  })
  it("segmentPath: ruta decodificada cuando hay trazado; recta con su motivo cuando no", () => {
    const segs = daySegments(day, true)
    const shapes = {
      "1-2": { kind: "ruta" as const, polyline: "_p~iF~ps|U_ulLnnqC_mqNvxq`@" },
      "2-9": { kind: "recta" as const, polyline: null },
    }
    expect(segmentPath(segs[0], shapes)).toEqual({ kind: "ruta", path: [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]] })
    expect(segmentPath(segs[1], shapes)).toEqual({ kind: "recta", path: [[4.69, -74.04], [-12.05, -77.04]] })
    expect(segmentPath(segs[2], shapes).kind).toBe("pendiente")
  })
})
