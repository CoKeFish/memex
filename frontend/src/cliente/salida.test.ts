import { describe, expect, it } from "vitest"
import type { TransportLeg } from "@/data/transport"
import { pasoSalida } from "./salida"

const leg = (p: Partial<TransportLeg>): TransportLeg =>
  ({
    eventId: 1,
    date: "2026-10-19",
    kind: "tramo",
    status: "ok",
    leaveAt: "2026-10-19T14:32:00-05:00",
    recommendedMode: "transit",
    modes: { transit: { durationS: 1860, leaveAt: "2026-10-19T14:32:00-05:00" } },
    ...p,
  }) as TransportLeg

describe("pasoSalida", () => {
  it("dice a qué hora salir, en qué y cuánto tarda", () => {
    expect(pasoSalida(leg({}))).toEqual({ hora: "14:32", accion: "Salir", como: "bus, 31 min", alerta: "", tono: "ok" })
  })
  it("avisa si no alcanza el tiempo o queda justo", () => {
    expect(pasoSalida(leg({ status: "no_llega" }))?.alerta).toBe("No alcanza el tiempo")
    expect(pasoSalida(leg({ status: "justo" }))?.tono).toBe("justo")
  })
  it("vuelo: hora de estar en el aeropuerto", () => {
    expect(pasoSalida(leg({ kind: "vuelo" }))?.accion).toBe("Estar en el aeropuerto")
  })
  it("nada si ya pasó o no hay datos", () => {
    expect(pasoSalida(leg({ status: "pasado" }))).toBeNull()
    expect(pasoSalida(leg({ leaveAt: null }))).toBeNull()
    expect(pasoSalida(leg({ recommendedMode: null }))).toBeNull()
    expect(pasoSalida(undefined)).toBeNull()
  })
})
