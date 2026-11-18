import { describe, expect, it } from "vitest"
import type { Tarea } from "@/data/tareas"
import type { ConsolidatedEvent } from "@/types/domain"
import {
  agruparTareas,
  ciudadDeZona,
  diasEntre,
  enlaceEnApp,
  enZona,
  esLejana,
  eventosDelDia,
  fechaLarga,
  hoyIso,
  horario,
  nombreDia,
  plazo,
  saludo,
  sumarDias,
  wallclockEnZona,
  ZONA_CASA,
} from "./dias"

const ev = (p: Partial<ConsolidatedEvent>): ConsolidatedEvent =>
  ({
    id: 1,
    title: "x",
    startsOn: "2026-10-22",
    endsOn: null,
    startTime: null,
    endTime: null,
    location: "",
    description: "",
    placeName: null,
    placeAddress: null,
    memberCount: 1,
    origins: [],
    protected: false,
    priorityRank: 0,
    members: [],
    commitment: "confirmado",
    ...p,
  }) as ConsolidatedEvent

const tarea = (p: Partial<Tarea>): Tarea =>
  ({ id: 1, title: "t", dueOn: null, priority: "normal", status: "pendiente", isParent: false, ...p }) as Tarea

describe("zona del dueño", () => {
  it("una hora de pared de casa dicha en otra zona (Lisboa en invierno, +5 h)", () => {
    expect(wallclockEnZona("2026-10-30", "17:25", ZONA_CASA, "Europe/Lisbon")).toEqual({
      dia: "2026-10-30",
      hora: "22:25",
    })
  })

  it("cruza la medianoche: las 20:00 en Bogotá son la 01:00 del día siguiente en Lisboa", () => {
    expect(wallclockEnZona("2026-11-10", "20:00", ZONA_CASA, "Europe/Lisbon")).toEqual({
      dia: "2026-11-11",
      hora: "01:00",
    })
  })

  it("hacia atrás: las 11:00 en Bogotá son las 10:00 en Ciudad de México", () => {
    expect(wallclockEnZona("2026-11-10", "11:00", ZONA_CASA, "America/Mexico_City")).toEqual({
      dia: "2026-11-10",
      hora: "10:00",
    })
  })

  it("enZona mueve inicio y fin juntos, deja los de todo el día y no toca nada en casa", () => {
    const noche = ev({ startsOn: "2026-11-10", startTime: "20:00:00", endTime: "22:30:00" })
    const todoElDia = ev({ id: 2, startsOn: "2026-11-10" })
    const [a, b] = enZona([noche, todoElDia], "Europe/Lisbon")
    expect(a).toMatchObject({ startsOn: "2026-11-11", startTime: "01:00", endTime: "03:30", endsOn: null })
    expect(b).toBe(todoElDia)
    expect(enZona([noche], ZONA_CASA)[0]).toBe(noche)
  })

  it("enZona: un fin que cae en otro día que el inicio queda con endsOn", () => {
    const e = ev({ startsOn: "2026-11-10", startTime: "17:00:00", endTime: "20:00:00" })
    expect(enZona([e], "Europe/Lisbon")[0]).toMatchObject({
      startsOn: "2026-11-10",
      startTime: "22:00",
      endsOn: "2026-11-11",
      endTime: "01:00",
    })
  })
})

describe("fechas", () => {
  it("hoy en Bogotá aunque en UTC ya sea mañana", () => {
    expect(hoyIso(new Date("2026-10-20T03:30:00Z"), ZONA_CASA)).toBe("2026-10-19")
  })
  it("suma y resta días", () => {
    expect(sumarDias("2026-10-31", 1)).toBe("2026-11-01")
    expect(diasEntre("2026-10-19", "2026-10-22")).toBe(3)
  })
  it("dice el día en palabras", () => {
    expect(nombreDia("2026-10-19", "2026-10-19")).toBe("Hoy")
    expect(nombreDia("2026-10-20", "2026-10-19")).toBe("Mañana")
    expect(nombreDia("2026-10-22", "2026-10-19")).toBe("Jueves 22 de octubre")
    expect(fechaLarga("2027-01-04", "2026-10-19")).toBe("lunes 4 de enero de 2027")
  })
  it("plazos", () => {
    expect(plazo("2026-10-16", "2026-10-19")).toEqual({ texto: "venció hace 3 días", tono: "vencida" })
    expect(plazo("2026-10-19", "2026-10-19").tono).toBe("hoy")
    expect(plazo("2026-10-22", "2026-10-19").texto).toBe("jueves (en 3 días)")
    expect(plazo("2026-11-20", "2026-10-19").texto).toBe("20 nov")
  })
  it("horario", () => {
    expect(horario({ startTime: "15:10:00", endTime: null })).toBe("15:10")
    expect(horario({ startTime: "11:00", endTime: "13:00" })).toBe("11:00–13:00")
    expect(horario({ startTime: null, endTime: null })).toBeNull()
  })
  it("saludo por hora local", () => {
    expect(saludo(new Date("2026-10-19T13:00:00Z"))).toBe("Buenos días") // 8:00 Bogotá
    expect(saludo(new Date("2026-10-20T01:00:00Z"))).toBe("Buenas noches") // 20:00
  })
})

describe("eventosDelDia", () => {
  it("solo los míos por default, ordenados (todo el día primero)", () => {
    const es = [
      ev({ id: 1, title: "Clase", startTime: "15:10" }),
      ev({ id: 2, title: "Hackathon", commitment: "anuncio" }),
      ev({ id: 3, title: "Cumpleaños" }),
      ev({ id: 4, title: "Mindfulness", startTime: "11:00", commitment: "provisional" }),
    ]
    expect(eventosDelDia(es, "2026-10-22").map((e) => e.id)).toEqual([3, 4, 1])
    expect(eventosDelDia(es, "2026-10-22", true).map((e) => e.id)).toContain(2)
  })
  it("las convocatorias presenciales fuera de tu zona quedan aparte; lo tuyo, nunca", () => {
    const es = [
      ev({ id: 1, title: "Charla en línea", commitment: "anuncio" }),
      ev({ id: 2, title: "Feria en otra ciudad", commitment: "anuncio", fueraDeZona: true }),
      ev({ id: 3, title: "Mi viaje", fueraDeZona: true }),
    ]
    expect(eventosDelDia(es, "2026-10-22").map((e) => e.id)).toEqual([3])
    expect(eventosDelDia(es, "2026-10-22", true).map((e) => e.id)).toEqual([1, 3])
    expect(eventosDelDia(es, "2026-10-22", true, true).map((e) => e.id)).toEqual([1, 2, 3])
    expect(esLejana(es[1])).toBe(true)
    expect(esLejana(es[2])).toBe(false)
  })
  it("un viaje de 2 días aparece ambos días; una convocatoria de un mes solo el primero", () => {
    const vuelo = ev({ id: 5, startsOn: "2026-10-23", endsOn: "2026-10-24" })
    const largo = ev({ id: 6, startsOn: "2026-10-01", endsOn: "2026-10-31" })
    expect(eventosDelDia([vuelo, largo], "2026-10-24").map((e) => e.id)).toEqual([5])
    expect(eventosDelDia([vuelo, largo], "2026-10-01").map((e) => e.id)).toEqual([6])
  })
})

describe("agruparTareas", () => {
  it("agrupa por plazo y omite proyectos y cerradas", () => {
    const g = agruparTareas(
      [
        tarea({ id: 1, dueOn: "2026-10-10" }),
        tarea({ id: 2, dueOn: "2026-10-19", priority: "baja" }),
        tarea({ id: 3, dueOn: "2026-10-19", priority: "alta" }),
        tarea({ id: 4, dueOn: "2026-10-21" }),
        tarea({ id: 5 }),
        tarea({ id: 6, isParent: true }),
        tarea({ id: 7, status: "completada" }),
      ],
      "2026-10-19",
    )
    expect(g.map((x) => [x.grupo, x.tareas.map((t) => t.id)])).toEqual([
      ["vencidas", [1]],
      ["hoy", [3, 2]],
      ["semana", [4]],
      ["sin_fecha", [5]],
    ])
  })
})

describe("enlaceEnApp", () => {
  it("lleva a la vista de la app cuando existe", () => {
    expect(enlaceEnApp("/finanzas?tab=pendientes")).toBe("/app/plata")
    expect(enlaceEnApp("/asuntos/12")).toBe("/app/asuntos/12")
    expect(enlaceEnApp("/grafo")).toBe("/grafo")
    expect(enlaceEnApp(null)).toBeNull()
  })
})

describe("ciudadDeZona", () => {
  it("nombra la ciudad de la zona en español", () => {
    expect(ciudadDeZona("Europe/Lisbon")).toBe("Lisboa")
    expect(ciudadDeZona("Europe/Madrid")).toBe("Madrid")
    expect(ciudadDeZona("America/New_York")).toBe("Nueva York")
    expect(ciudadDeZona("+01:00")).toBe("UTC+01:00")
    expect(ciudadDeZona(undefined)).toBe("")
  })
})
