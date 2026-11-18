// «Programa»: el minuto a minuto DENTRO de un evento, en un desplegable (una hackatón con su
// registro, presentación del reto y conformación de equipos es UN evento, no cinco). Las horas
// son las que dice el mensaje; si es hoy, el paso que está corriendo va marcado.
import { useState } from "react"
import { ChevronDown, ListOrdered } from "lucide-react"
import { cn } from "@/lib/utils"
import type { ConsolidatedEvent } from "@/types/domain"
import { hoyIso, zonaActual } from "./dias"
import { pasoActual } from "./itinerario"

function horaAhora(): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: zonaActual(),
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date())
}

export function Programa({
  e,
  dia,
  abiertoInicial = false,
}: {
  e: ConsolidatedEvent
  dia: string
  /** En el resumen del evento el programa ya viene abierto. */
  abiertoInicial?: boolean
}) {
  const [abierto, setAbierto] = useState(abiertoInicial)
  const pasos = e.itinerario ?? []
  if (pasos.length === 0) return null
  const actual = dia === hoyIso() ? pasoActual(pasos, horaAhora()) : null

  return (
    <>
      <button
        type="button"
        onClick={() => setAbierto((a) => !a)}
        aria-expanded={abierto}
        className="inline-flex h-7 items-center gap-1 rounded-full border-2 border-c-borde bg-c-sup px-2.5 text-[13px] font-bold"
      >
        <ListOrdered className="size-3.5" aria-hidden />
        Programa ({pasos.length})
        <ChevronDown className={cn("size-3.5 transition-transform", abierto && "rotate-180")} aria-hidden />
      </button>
      {abierto ? (
        // `basis-full`: dentro de la fila de botones del evento, el programa baja a su propia línea
        // `data-quieto`: tocar el programa abierto no abre el resumen de la fila
        <ol
          data-quieto
          className="c-caja basis-full cursor-default overflow-hidden bg-c-sup [&>li+li]:border-t-2 [&>li+li]:border-c-borde"
        >
          {pasos.map((p, i) => (
            <li
              key={`${p.hora ?? "-"}-${p.titulo}`}
              className={cn("flex gap-3 px-3.5 py-2.5", i === actual && "bg-c-lila text-c-sobre")}
              aria-current={i === actual ? "step" : undefined}
            >
              <span className="c-cond w-[52px] shrink-0 text-[16px] leading-snug font-extrabold">
                {p.hora ?? "—"}
                {p.fin ? <span className="block text-[12px] font-semibold opacity-80">a {p.fin}</span> : null}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-[15px] leading-snug font-bold">
                  {p.titulo}
                  {i === actual ? <span className="ml-1.5 text-[12px] font-extrabold">· Ahora</span> : null}
                </span>
                {p.detalle ? (
                  <span className={cn("block text-[13px] font-medium", i !== actual && "text-c-tenue")}>
                    {p.detalle}
                  </span>
                ) : null}
              </span>
            </li>
          ))}
        </ol>
      ) : null}
    </>
  )
}
