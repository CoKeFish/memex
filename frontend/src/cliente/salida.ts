// El paso «salir a las…» que cuelga de un evento cuando hay plan de viaje (puro, sin React).
import type { TransportLeg } from "@/data/transport"
import { MODE_LABEL, fmtMin, hhmmIso } from "@/lib/transport"

export type TonoSalida = "ok" | "justo" | "no_llega"

export interface PasoSalida {
  /** HH:MM de salida (o de estar en el aeropuerto). */
  hora: string
  /** «Salir» o «Estar en el aeropuerto». */
  accion: string
  /** «bus, 31 min» */
  como: string
  /** Advertencia en palabras si no da el tiempo o queda justo; "" si va bien. */
  alerta: string
  tono: TonoSalida
}

/** El paso de salida de un tramo; null si el tramo no dice nada útil (ya pasó, sin datos). */
export function pasoSalida(leg: TransportLeg | undefined): PasoSalida | null {
  if (!leg || leg.status === "pasado" || !leg.leaveAt) return null
  if (leg.kind === "vuelo") {
    return { hora: hhmmIso(leg.leaveAt), accion: "Estar en el aeropuerto", como: "", alerta: "", tono: "ok" }
  }
  if (!leg.recommendedMode) return null
  const est = leg.modes[leg.recommendedMode]
  const modo = MODE_LABEL[leg.recommendedMode] ?? leg.recommendedMode
  const tono: TonoSalida = leg.status === "no_llega" ? "no_llega" : leg.status === "justo" ? "justo" : "ok"
  return {
    hora: hhmmIso(leg.leaveAt),
    accion: "Salir",
    como: est ? `${modo}, ${fmtMin(est.durationS)}` : modo,
    alerta: tono === "no_llega" ? "No alcanza el tiempo" : tono === "justo" ? "Queda justo" : "",
    tono,
  }
}
