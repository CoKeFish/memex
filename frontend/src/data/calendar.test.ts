import { describe, expect, it } from "vitest"
import type { ConsolidatedEvent, SesionDia } from "@/types/domain"
import { conSesion, expandOccurrences } from "./calendar"

function serie(extra: Partial<ConsolidatedEvent> = {}): ConsolidatedEvent {
  return {
    id: 7,
    title: "Curso de cerámica",
    startsOn: "2026-06-03",
    endsOn: null,
    startTime: "18:00",
    endTime: "19:00",
    location: "Sala A",
    description: "Diez clases",
    placeName: "Sala A",
    placeAddress: "Calle 1 # 2-3",
    placeLat: 4.6,
    placeLng: -74.1,
    memberCount: 2,
    origins: ["extraction"],
    protected: false,
    priorityRank: 0,
    members: [],
    recurrence: ["RRULE:FREQ=WEEKLY;BYDAY=WE"],
    occurrences: ["2026-06-10", "2026-06-17", "2026-06-24"],
    enlaces: [],
    ...extra,
  }
}

const sesion: SesionDia = {
  dia: "2026-06-17",
  titulo: "Curso de cerámica — Sesión 3: esmaltes",
  lugar: "Sala B",
  detalle: "Hoy vemos esmaltes",
  enlaces: [
    { url: "https://zoom.us/j/1", tipo: "reunion", etiqueta: "", host: "zoom.us", clave: "zoom.us/j/1" },
  ],
  mensajes: [41],
}

describe("expandOccurrences", () => {
  it("el día con aviso propio muestra lo de esa sesión; los demás, lo de la serie", () => {
    const dias = expandOccurrences([serie({ sesiones: [sesion] })])
    expect(dias.map((d) => [d.occursOn, d.title])).toEqual([
      ["2026-06-10", "Curso de cerámica"],
      ["2026-06-17", "Curso de cerámica — Sesión 3: esmaltes"],
      ["2026-06-24", "Curso de cerámica"],
    ])
    const [, hoy, despues] = dias
    expect([hoy.location, hoy.description, hoy.serieTitulo]).toEqual([
      "Sala B",
      "Hoy vemos esmaltes",
      "Curso de cerámica",
    ])
    expect(hoy.enlaces?.map((e) => e.host)).toEqual(["zoom.us"])
    // Otro lugar ese día: las coordenadas de la serie ya no valen.
    expect([hoy.placeName, hoy.placeLat]).toEqual([null, null])
    expect([despues.location, despues.placeLat, despues.serieTitulo]).toEqual(["Sala A", 4.6, undefined])
    // Sigue siendo el mismo evento: mismo id en todos los días.
    expect(new Set(dias.map((d) => d.id))).toEqual(new Set([7]))
  })

  it("lo que el aviso no trae sigue siendo de la serie", () => {
    const e = conSesion(serie(), { ...sesion, lugar: "", detalle: "", enlaces: [] })
    expect([e.location, e.description, e.placeLat]).toEqual(["Sala A", "Diez clases", 4.6])
    expect(conSesion(serie(), { ...sesion, titulo: "Curso de cerámica" }).serieTitulo).toBeUndefined()
  })

  it("un evento que no se repite queda igual", () => {
    const unico = serie({ recurrence: [], occurrences: [] })
    expect(expandOccurrences([unico])).toEqual([unico])
  })
})
