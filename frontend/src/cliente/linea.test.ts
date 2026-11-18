import { describe, expect, it } from "vitest"
import type { TransportLeg } from "@/data/transport"
import type { ConsolidatedEvent } from "@/types/domain"
import { lineaDelDia } from "./linea"

const ev = (id: number, startTime: string | null, endTime: string | null = null): ConsolidatedEvent =>
  ({ id, title: `e${id}`, startsOn: "2026-10-19", startTime, endTime, commitment: "confirmado" }) as ConsolidatedEvent

const leg = (leaveAt: string): TransportLeg =>
  ({
    kind: "tramo",
    status: "ok",
    leaveAt: `2026-10-19T${leaveAt}:00-05:00`,
    recommendedMode: "transit",
    modes: { transit: { durationS: 1800 } },
  }) as unknown as TransportLeg

describe("lineaDelDia", () => {
  it("intercala la salida antes del evento, separa lo de todo el día y marca ahora", () => {
    const es = [ev(1, "09:00", "10:00"), ev(2, null), ev(3, "15:10")]
    const legs = new Map([[3, leg("14:32")]])
    const l = lineaDelDia(es, (e) => legs.get(e.id), "12:00")
    expect(l.todoElDia.map((e) => e.id)).toEqual([2])
    expect(l.items.map((it) => `${it.tipo}@${it.hora}`)).toEqual([
      "evento@09:00",
      "ahora@12:00",
      "salida@14:32",
      "evento@15:10",
    ])
    expect(l.items[0].tipo === "evento" && l.items[0].pasado).toBe(true)
  })
  it("otro día: sin marca de ahora ni nada apagado", () => {
    const l = lineaDelDia([ev(1, "09:00")], () => undefined, null)
    expect(l.items).toHaveLength(1)
    expect(l.items[0].tipo === "evento" && l.items[0].pasado).toBe(false)
  })
  it("ahora al final si ya pasó todo", () => {
    const l = lineaDelDia([ev(1, "09:00")], () => undefined, "22:00")
    expect(l.items.at(-1)?.tipo).toBe("ahora")
  })
  it("en Hoy, lo que ya terminó no sale (sin fin cargado dura una hora)", () => {
    const es = [ev(1, "09:00", "10:00"), ev(2, "11:30"), ev(3, "15:10", "16:50")]
    const legs = new Map([[1, leg("08:30")]])
    const l = lineaDelDia(es, (e) => legs.get(e.id), "12:00", { sinTerminados: true })
    expect(l.items.map((it) => `${it.tipo}@${it.hora}`)).toEqual(["evento@11:30", "ahora@12:00", "evento@15:10"])
    const tarde = lineaDelDia(es, () => undefined, "16:50", { sinTerminados: true })
    expect(tarde.items).toEqual([])
  })
})

describe("una jornada con programa", () => {
  it("no se va de Hoy hasta que termina su último paso", () => {
    const dia2 = {
      ...ev(9, "08:30"),
      itinerario: [
        { hora: "08:30", fin: null, titulo: "Design Thinking", detalle: "" },
        { hora: "09:00", fin: "10:40", titulo: "Mentorías", detalle: "" },
        { hora: "10:40", fin: null, titulo: "Ajustes", detalle: "" },
      ],
    } as ConsolidatedEvent
    expect(lineaDelDia([dia2], () => undefined, "09:40", { sinTerminados: true }).items[0].tipo).toBe("evento")
    expect(lineaDelDia([dia2], () => undefined, "11:39", { sinTerminados: true }).items[0].tipo).toBe("evento")
    expect(lineaDelDia([dia2], () => undefined, "11:41", { sinTerminados: true }).items).toHaveLength(0)
  })
})
