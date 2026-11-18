// El paso del programa que está corriendo: el último que ya empezó y cuyo fin (o el inicio del
// siguiente) todavía no llega. Horas «HH:MM» comparadas como texto (mismo formato, mismo día).
import type { PasoItinerario } from "@/types/domain"

export function pasoActual(pasos: PasoItinerario[], ahora: string): number | null {
  let actual: number | null = null
  pasos.forEach((p, i) => {
    if (p.hora && p.hora <= ahora) actual = i
  })
  if (actual === null) return null
  const p = pasos[actual]
  const siguiente = pasos.slice(actual + 1).find((x) => x.hora)?.hora ?? null
  const hasta = p.fin ?? siguiente
  // Sin fin ni siguiente: el último paso «corre» una hora, no el resto del día.
  if (hasta === null) return sumarMinutos(p.hora as string, 60) > ahora ? actual : null
  return ahora < hasta ? actual : null
}

function sumarMinutos(hora: string, min: number): string {
  const [h, m] = hora.split(":").map(Number)
  const t = Math.min(h * 60 + m + min, 23 * 60 + 59)
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`
}
