// «Cómo llegar» a un compromiso: desplegable con el viaje en carro (contando lo que tarda en llegar
// el Uber) y en bus desde DONDE ESTÁS (la última ubicación del celular; si es vieja, desde casa),
// a qué hora salir para llegar a tiempo y la ruta en Google Maps (ahí se ven las líneas de bus).
// A esa hora, si no se va acercando al lugar, memex avisa al teléfono.
import { useState } from "react"
import { Bus, Car, ChevronDown, ExternalLink, Route } from "lucide-react"
import { apiGet } from "@/lib/api"
import { cn } from "@/lib/utils"
import type { ConsolidatedEvent } from "@/types/domain"
import { zonaActual } from "./dias"

interface RutaModo {
  modo: "carro" | "bus"
  viaje_min: number
  espera_min: number
  distancia_km: number
  salir_a: string | null
}

interface Ruta {
  origen: string
  origen_hace_min: number | null
  modos: RutaModo[]
  maps_carro: string
  maps_bus: string
}

function hora(iso: string): string {
  return new Intl.DateTimeFormat("es-CO", { timeZone: zonaActual(), hour: "numeric", minute: "2-digit" }).format(
    new Date(iso),
  )
}

export function ComoLlegar({ e, dia }: { e: ConsolidatedEvent; dia: string }) {
  const [abierto, setAbierto] = useState(false)
  const [ruta, setRuta] = useState<Ruta | null>(null)
  const [error, setError] = useState<string | null>(null)
  if (e.placeLat == null || e.placeLng == null || !e.startTime) return null
  const { placeLat: lat, placeLng: lng, startTime } = e

  function alternar() {
    const abrir = !abierto
    setAbierto(abrir)
    if (abrir && !ruta) {
      setError(null)
      const qs = new URLSearchParams({ lat: String(lat), lng: String(lng), llegar: `${dia}T${startTime.slice(0, 5)}` })
      apiGet<Ruta>(`/transport/ruta?${qs.toString()}`).then(setRuta, (err: unknown) =>
        setError(err instanceof Error ? err.message : String(err)),
      )
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={alternar}
        aria-expanded={abierto}
        className="inline-flex h-7 items-center gap-1 rounded-full border-2 border-c-borde bg-c-sup px-2.5 text-[13px] font-bold"
      >
        <Route className="size-3.5" aria-hidden />
        Cómo llegar
        <ChevronDown className={cn("size-3.5 transition-transform", abierto && "rotate-180")} aria-hidden />
      </button>
      {abierto ? (
        // `basis-full`: dentro de la fila de botones del evento, el panel baja a su propia línea
        // `data-quieto`: tocar el panel abierto no abre el resumen de la fila
        <div data-quieto className="c-caja basis-full cursor-default space-y-3 bg-c-sup px-3.5 py-3">
          {error ? <p className="text-[14px] font-bold text-c-coral">{error}</p> : null}
          {!ruta && !error ? <p className="text-[14px] font-semibold text-c-tenue">Calculando…</p> : null}
          {ruta ? (
            <>
              <p className="text-[13px] font-semibold text-c-tenue">
                Desde {ruta.origen}
                {ruta.origen_hace_min != null
                  ? ruta.origen_hace_min < 2
                    ? " (ahora)"
                    : ` (hace ${ruta.origen_hace_min} min)`
                  : ""}
              </p>
              {ruta.modos.map((m) => (
                <div key={m.modo} className="flex items-start gap-3 border-t-2 border-c-borde pt-3">
                  <span className="grid size-9 shrink-0 place-items-center rounded-md border-2 border-c-borde bg-c-suave">
                    {m.modo === "carro" ? (
                      <Car className="size-4" aria-hidden />
                    ) : (
                      <Bus className="size-4" aria-hidden />
                    )}
                  </span>
                  <div className="min-w-0 flex-1 space-y-1">
                    <p className="text-[16px] leading-tight font-extrabold">
                      {m.modo === "carro" ? "Carro" : "Bus"}, <span className="c-cond">{m.viaje_min} min</span>
                      {m.espera_min ? (
                        <span className="text-[13px] font-semibold text-c-tenue"> + {m.espera_min} de espera</span>
                      ) : null}
                    </p>
                    {m.salir_a ? (
                      <p className="text-[15px] font-bold">
                        Sal a las{" "}
                        <span className="c-cond text-[17px] font-extrabold whitespace-nowrap">{hora(m.salir_a)}</span>
                      </p>
                    ) : null}
                    <a
                      href={m.modo === "carro" ? ruta.maps_carro : ruta.maps_bus}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={`Ver la ruta en ${m.modo === "carro" ? "carro" : "bus"}`}
                      className="inline-flex h-8 items-center gap-1 rounded-full border-2 border-c-borde bg-c-sup px-2.5 text-[13px] font-bold"
                    >
                      Ver la ruta
                      <ExternalLink className="size-3.5" aria-hidden />
                    </a>
                  </div>
                </div>
              ))}
              {ruta.modos.length === 0 ? (
                <p className="text-[14px] font-semibold text-c-tenue">No se pudo calcular la ruta.</p>
              ) : null}
              <p className="text-[13px] font-medium text-c-tenue">
                A la hora de salir, si no vas en camino, te llega un aviso.
              </p>
            </>
          ) : null}
        </div>
      ) : null}
    </>
  )
}
