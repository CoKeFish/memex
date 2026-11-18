import { describe, expect, it } from "vitest"
import type { Tarea } from "@/data/tareas"
import {
  agruparPorVentana,
  avisarEn,
  idPreparativo,
  preparativoDeTarea,
  resumenEvento,
  tareaIdDePreparativo,
  ventana,
  type Preparativo,
} from "./preparativos"

const prep = (p: Partial<Preparativo>): Preparativo => ({
  id: "x",
  texto: "Cargar la tablet",
  momento: "noche_antes",
  avisarEn: "2026-10-20T21:00:00-05:00",
  origen: "regla",
  estado: "pendiente",
  para: { tipo: "evento", id: 1, titulo: "Clase", dia: "2026-10-21", hora: "15:10" },
  ...p,
})

describe("avisarEn", () => {
  it("calcula la hora del aviso según el momento", () => {
    expect(avisarEn("noche_antes", "2026-10-21", "15:10")).toBe("2026-10-20T21:00:00-05:00")
    expect(avisarEn("dia_antes", "2026-11-01", null)).toBe("2026-10-31T18:00:00-05:00")
    expect(avisarEn("manana", "2026-10-21", "15:10")).toBe("2026-10-21T07:00:00-05:00")
    expect(avisarEn("al_salir", "2026-10-21", "15:10", "14:32")).toBe("2026-10-21T14:32:00-05:00")
    expect(avisarEn("al_salir", "2026-10-21", "15:10")).toBe("2026-10-21T14:10:00-05:00")
  })
})

describe("ventana", () => {
  const ahora = "2026-10-20T10:00:00-05:00"
  it("ubica cada aviso respecto a ahora", () => {
    expect(ventana(prep({}), ahora)).toBe("esta_noche")
    expect(ventana(prep({ avisarEn: "2026-10-20T08:00:00-05:00" }), ahora)).toBe("ahora")
    expect(ventana(prep({ avisarEn: "2026-10-21T07:00:00-05:00" }), ahora)).toBe("manana")
    expect(ventana(prep({ avisarEn: "2026-10-24T21:00:00-05:00" }), ahora)).toBe("luego")
    expect(
      ventana(prep({ para: { tipo: "evento", id: 1, titulo: "x", dia: "2026-10-19", hora: "09:00" } }), ahora),
    ).toBe("pasado")
  })
  it("agrupa sin lo descartado ni lo que ya pasó", () => {
    const g = agruparPorVentana(
      [
        prep({ id: "a" }),
        prep({ id: "b", estado: "descartado" }),
        prep({ id: "c", avisarEn: "2026-10-21T07:00:00-05:00" }),
      ],
      ahora,
    )
    expect(g.map((x) => [x.ventana, x.items.map((i) => i.id)])).toEqual([
      ["esta_noche", ["a"]],
      ["manana", ["c"]],
    ])
  })
})

const tarea = (t: Partial<Tarea>): Tarea => ({
  id: 444,
  title: "Llevar dos documentos con foto y audífonos de cable",
  description: "",
  dueOn: "2026-10-22",
  priority: "normal",
  category: "otro",
  status: "pendiente",
  asuntoId: null,
  asuntoName: null,
  doneAt: null,
  evento: { id: 1194, titulo: "Examen de inglés", dia: "2026-10-22", hora: "14:30" },
  momento: null,
  dueSource: null,
  origin: "extraction",
  discardReason: null,
  sourceInboxIds: [18716],
  parentId: null,
  links: [],
  isParent: false,
  overdue: false,
  createdAt: "2026-10-20T01:26:19Z",
  updatedAt: "2026-10-20T01:26:19Z",
  ...t,
})

describe("preparativoDeTarea", () => {
  it("una tarea para un evento es un preparativo que avisa la noche antes por default", () => {
    const p = preparativoDeTarea(tarea({}))
    expect(p).toMatchObject({
      id: "tarea-444",
      texto: "Llevar dos documentos con foto y audífonos de cable",
      momento: "noche_antes",
      avisarEn: "2026-10-21T21:00:00-05:00",
      origen: "correo",
      estado: "pendiente",
      para: { tipo: "evento", id: 1194, titulo: "Examen de inglés", dia: "2026-10-22", hora: "14:30" },
      fuenteInboxIds: [18716],
    })
    expect(tareaIdDePreparativo(p!.id)).toBe(444)
    expect(tareaIdDePreparativo("evento-7-2026-10-21-cargar")).toBeNull()
  })
  it("respeta el momento guardado y traduce el estado y el origen", () => {
    expect(preparativoDeTarea(tarea({ momento: "manana", status: "completada", origin: "manual" }))).toMatchObject({
      momento: "manana",
      avisarEn: "2026-10-22T07:00:00-05:00",
      estado: "listo",
      origen: "manual",
    })
    expect(preparativoDeTarea(tarea({ status: "cancelada", momento: "cualquiera" }))).toMatchObject({
      estado: "descartado",
      momento: "noche_antes",
    })
    expect(preparativoDeTarea(tarea({ evento: null }))).toBeNull()
  })
})

describe("varios", () => {
  it("resume y arma ids estables", () => {
    expect(resumenEvento([prep({}), prep({ estado: "listo" }), prep({ estado: "descartado" })])).toEqual({
      total: 2,
      listos: 1,
    })
    expect(idPreparativo("evento", 7, "2026-10-21", "Llevar la cédula")).toBe("evento-7-2026-10-21-llevar-la-cedula")
  })
})
