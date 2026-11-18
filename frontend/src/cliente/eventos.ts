// Los eventos para el cliente de uso diario: los de la API (en hora de casa) ya dichos en la zona
// donde está el dueño. Toda pantalla de la app los pide por acá, nunca por `fetchCalendarEvents`
// directo, para que «hoy», la línea del día y las horas coincidan con el reloj del dispositivo.
import { fetchCalendarEvents } from "@/data/calendar"
import type { ConsolidatedEvent } from "@/types/domain"
import { enZona } from "./dias"

export async function fetchEventosEnZona(): Promise<ConsolidatedEvent[]> {
  return enZona(await fetchCalendarEvents())
}

/** Los mensajes de los que salió un evento (los de todos sus miembros, sin repetir). */
export function idsDeEvento(e: Pick<ConsolidatedEvent, "members">): number[] {
  return [...new Set((e.members ?? []).flatMap((m) => m.sourceInboxIds ?? []))]
}
