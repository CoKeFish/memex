import { describe, expect, it } from "vitest"
import type { TransportLeg } from "@/data/transport"
import { decodePolyline, fmtMin, hhmmIso, legLine, legPaths, legTone, legsByEvent } from "./transport"

function leg(over: Partial<TransportLeg> = {}): TransportLeg {
  return {
    eventId: 7,
    title: "Clase",
    date: "2026-06-17",
    eventStart: "2026-06-17T09:00:00-05:00",
    eventEnd: "2026-06-17T11:00:00-05:00",
    originKind: "casa",
    origin: { id: 1, name: "Casa", address: null, lat: 4.64, lng: -74.07, eventId: null, title: null },
    prevEnd: null,
    dest: { id: 2, name: "Campus", address: "Campus 123", lat: 4.69, lng: -74.04, eventId: null, title: null },
    kind: "tramo",
    status: "ok",
    bufferS: 600,
    travelS: 2700,
    leaveAt: "2026-06-17T08:05:00-05:00",
    recommendedMode: "transit",
    modes: {
      uber: { durationS: 1200, distanceM: 6000, leaveAt: "2026-06-17T08:30:00-05:00", arrivalAt: null, fits: null, polyline: "uuuu", summary: "" },
      transit: { durationS: 2700, distanceM: 7000, leaveAt: "2026-06-17T08:05:00-05:00", arrivalAt: null, fits: null, polyline: "_p~iF~ps|U_ulLnnqC_mqNvxq`@", summary: "B12 (bus)" },
    },
    computedAt: "2026-06-17T06:00:00-05:00",
    ...over,
  }
}

describe("decodePolyline", () => {
  it("decodifica el ejemplo de referencia de Google", () => {
    const pts = decodePolyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    expect(pts).toEqual([
      [38.5, -120.2],
      [40.7, -120.95],
      [43.252, -126.453],
    ])
  })
  it("cadena vacía → sin puntos", () => {
    expect(decodePolyline("")).toEqual([])
  })
})

describe("formato", () => {
  it("fmtMin redondea a minutos y pasa a horas", () => {
    expect(fmtMin(2700)).toBe("45 min")
    expect(fmtMin(3600)).toBe("1 h")
    expect(fmtMin(3900)).toBe("1 h 05")
  })
  it("hhmmIso toma la hora local del servidor sin reinterpretarla", () => {
    expect(hhmmIso("2026-06-17T08:05:00-05:00")).toBe("08:05")
    expect(hhmmIso(null)).toBe("--:--")
  })
})

describe("legLine", () => {
  it("tramo: salida recomendada, origen y los dos modos (el no recomendado con su hora)", () => {
    expect(legLine(leg())).toBe("salir 08:05 en bus desde casa · carro 20 min · salir 08:30 / bus 45 min (B12 (bus))")
  })
  it("desde el compromiso anterior", () => {
    const l = leg({ originKind: "anterior", origin: { id: 2, name: "Campus", address: null, lat: 0, lng: 0, eventId: 3, title: "Clase" } })
    expect(legLine(l)).toContain("desde «Clase»")
  })
  it("reglas sin red", () => {
    expect(legLine(leg({ kind: "mismo_lugar", modes: {} }))).toBe("mismo lugar que el anterior")
    expect(legLine(leg({ kind: "vuelo", leaveAt: "2026-06-17T12:30:00-05:00" }))).toBe("estar en el aeropuerto a las 12:30")
    expect(legLine(leg({ kind: "sin_origen", modes: {} }))).toContain("sin origen")
    expect(legLine(leg({ status: "pasado", modes: {}, leaveAt: null, recommendedMode: null }))).toBe("ya pasó")
    expect(legLine(leg({ status: "sin_datos", modes: {}, leaveAt: null, recommendedMode: null }))).toBe("sin datos del viaje")
  })
})

describe("tono y trazados", () => {
  it("legTone por estado", () => {
    expect(legTone({ status: "ok", kind: "tramo" })).toBe("ok")
    expect(legTone({ status: "justo", kind: "tramo" })).toBe("review")
    expect(legTone({ status: "no_llega", kind: "tramo" })).toBe("error")
    expect(legTone({ status: "pasado", kind: "tramo" })).toBe("muted")
  })
  it("legPaths decodifica solo los modos con trazado y pone el recomendado primero", () => {
    const paths = legPaths(leg({ modes: { ...leg().modes, a_pie: { durationS: 100, distanceM: 120, leaveAt: "x", arrivalAt: null, fits: null, polyline: null, summary: "" } } }))
    expect(paths.map((p) => p.mode)).toEqual(["transit", "uber"])
    expect(paths[0].recommended).toBe(true)
    expect(paths[0].path).toHaveLength(3)
  })
  it("legsByEvent indexa por evento y fecha", () => {
    expect(legsByEvent([leg()]).get("7-2026-06-17")?.title).toBe("Clase")
  })
})
