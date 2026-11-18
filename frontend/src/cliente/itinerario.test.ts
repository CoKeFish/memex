import { describe, expect, it } from "vitest"
import { pasoActual } from "./itinerario"

const paso = (hora: string | null, titulo: string, fin: string | null = null) => ({ hora, fin, titulo, detalle: "" })

describe("pasoActual", () => {
  const pasos = [paso("08:40", "Taller de pitch"), paso("09:00", "Presentación"), paso("09:50", "Jurado")]

  it("marca el que está corriendo hasta que empieza el siguiente", () => {
    expect(pasoActual(pasos, "08:30")).toBeNull()
    expect(pasoActual(pasos, "08:45")).toBe(0)
    expect(pasoActual(pasos, "09:00")).toBe(1)
  })

  it("el último dura una hora si no dice fin; con fin, hasta el fin", () => {
    expect(pasoActual(pasos, "10:30")).toBe(2)
    expect(pasoActual(pasos, "11:00")).toBeNull()
    expect(pasoActual([paso("09:00", "Mentorías", "10:40")], "10:41")).toBeNull()
  })
})
