// La línea del día (puro): eventos con hora, el paso «salir a las…» intercalado como un paso
// propio y la marca de «ahora». Lo de todo el día va aparte, arriba.
import type { TransportLeg } from "@/data/transport"
import type { ConsolidatedEvent } from "@/types/domain"
import { pasoSalida, type PasoSalida } from "./salida"

export type ItemLinea =
  | { tipo: "evento"; hora: string; e: ConsolidatedEvent; pasado: boolean }
  | { tipo: "salida"; hora: string; e: ConsolidatedEvent; paso: PasoSalida; pasado: boolean }
  | { tipo: "ahora"; hora: string }

export interface LineaDelDia {
  todoElDia: ConsolidatedEvent[]
  items: ItemLinea[]
}

/** Sin hora de fin, un evento se da por terminado una hora después de empezar (no al empezar:
 * una clase sin fin cargado no puede desaparecer en el minuto en que arranca). */
const DURACION_SIN_FIN_MIN = 60

function masMinutos(hora: string, min: number): string {
  const [h, m] = hora.slice(0, 5).split(":").map(Number)
  const t = Math.min(h * 60 + m + min, 24 * 60 - 1)
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`
}

/** El fin: el cargado o, sin él, una hora después de empezar. Con programa, nunca antes de que
 * termine su último paso (la jornada de 8:30 a 11:00 de una hackatón no se va a las 9:30). */
export function finDe(e: ConsolidatedEvent): string {
  let fin = e.endTime ? e.endTime.slice(0, 5) : masMinutos(e.startTime ?? "00:00", DURACION_SIN_FIN_MIN)
  for (const p of e.itinerario ?? []) {
    const paso = p.fin ?? (p.hora ? masMinutos(p.hora, DURACION_SIN_FIN_MIN) : null)
    if (paso && paso > fin) fin = paso
  }
  return fin
}

/** `ahora` (HH:MM) solo para el día de hoy: marca la posición actual y apaga lo que ya pasó.
 * `sinTerminados` (Hoy): lo que ya terminó no se muestra, ni su salida. */
export function lineaDelDia(
  eventos: ConsolidatedEvent[],
  legDe: (e: ConsolidatedEvent) => TransportLeg | undefined,
  ahora: string | null,
  { sinTerminados = false }: { sinTerminados?: boolean } = {},
): LineaDelDia {
  const todoElDia = eventos.filter((e) => !e.startTime)
  const items: ItemLinea[] = []
  for (const e of eventos) {
    if (!e.startTime) continue
    const hora = e.startTime.slice(0, 5)
    const fin = finDe(e)
    if (sinTerminados && ahora != null && fin <= ahora) continue
    const paso = pasoSalida(legDe(e))
    if (paso && paso.hora < hora) {
      items.push({ tipo: "salida", hora: paso.hora, e, paso, pasado: ahora != null && paso.hora < ahora })
    }
    items.push({ tipo: "evento", hora, e, pasado: ahora != null && fin < ahora })
  }
  // Orden por hora; a igual hora, la salida antes que el evento (sort estable).
  items.sort((a, b) => (a.hora < b.hora ? -1 : a.hora > b.hora ? 1 : 0))
  if (ahora != null && items.length > 0) {
    const i = items.findIndex((it) => it.hora > ahora)
    const marca: ItemLinea = { tipo: "ahora", hora: ahora }
    if (i === -1) items.push(marca)
    else items.splice(i, 0, marca)
  }
  return { todoElDia, items }
}
