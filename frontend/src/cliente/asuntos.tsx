// Filas de asunto del cliente (la lista «Asuntos» y la ficha): el asunto con su estado, plazo y
// tareas, y sus subasuntos debajo, cada nivel un poco más adentro.
import { useState } from "react"
import { Link } from "react-router-dom"
import { ChevronRight, Flag } from "lucide-react"
import type { Asunto } from "@/data/asuntos"
import { cn } from "@/lib/utils"
import type { NodoAsunto } from "./arbol"
import { plazo } from "./dias"
import { useMantener } from "./mantener"
import { BotonMas } from "./menu"
import { Organizar } from "./organizar"
import { useRecarga } from "./recarga"
import { Pastilla } from "./ui"

export function FilaAsunto({ a, hoy, sub = false }: { a: Asunto; hoy: string; sub?: boolean }) {
  const fecha = a.dueOn ?? a.proximaFecha
  const p = fecha ? plazo(fecha, hoy) : null
  const { recargar } = useRecarga()
  const [menu, setMenu] = useState(false)
  const mantener = useMantener(() => setMenu(true))
  return (
    <div className="flex items-center">
      <Link
        {...mantener}
        to={`/app/asuntos/${a.id}`}
        className={cn(
          "flex min-w-0 flex-1 items-center gap-3 select-none hover:bg-c-suave",
          sub ? "py-2.5 pr-1 pl-1" : "py-3.5 pr-1 pl-4",
        )}
      >
        <div className="min-w-0 flex-1 space-y-1.5">
          <p className={cn("leading-snug font-bold", sub ? "text-[15px]" : "text-[17px]")}>{a.name}</p>
          {a.stateText && !sub ? (
            <p className="line-clamp-2 text-[14px] font-medium text-c-tenue">{a.stateText}</p>
          ) : null}
          {p || a.tareasPendientes > 0 || a.priority === "alta" ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
              {p ? (
                <Pastilla tono={p.tono}>
                  {a.dueOn ? "Vence" : "Próximo"}: {p.texto}
                </Pastilla>
              ) : null}
              {a.priority === "alta" ? (
                <span className="inline-flex h-7 items-center gap-1 rounded-full border-2 border-c-borde bg-c-sup px-2.5 text-[13px] font-extrabold text-c-tinta">
                  <Flag className="size-3.5" aria-hidden />
                  Importante
                </span>
              ) : null}
              {a.tareasPendientes > 0 ? (
                <span className="text-[14px] font-medium text-c-tenue">
                  {a.tareasPendientes} {a.tareasPendientes === 1 ? "tarea pendiente" : "tareas pendientes"}
                </span>
              ) : null}
            </div>
          ) : null}
        </div>
        <ChevronRight className={cn("shrink-0", sub ? "size-4" : "size-5")} strokeWidth={2.5} aria-hidden />
      </Link>
      <BotonMas etiqueta={`Organizar «${a.name}»`} onClick={() => setMenu(true)} className={sub ? "" : "mr-1"} />
      <Organizar abierto={menu} onCerrar={() => setMenu(false)} asunto={a} descendientes={[]} onCambio={recargar} />
    </div>
  )
}

/** Un asunto con sus subasuntos debajo (cada nivel un poco más adentro, con su línea). */
export function NodoFila({ n, hoy, sub = false }: { n: NodoAsunto; hoy: string; sub?: boolean }) {
  return (
    <div>
      <FilaAsunto a={n.asunto} hoy={hoy} sub={sub} />
      {n.hijos.length > 0 ? (
        <div className={cn("border-l-[3px] border-c-borde pl-3", sub ? "mb-1 ml-1" : "mx-4 mb-3.5")}>
          {n.hijos.map((h) => (
            <NodoFila key={h.asunto.id} n={h} hoy={hoy} sub />
          ))}
        </div>
      ) : null}
    </div>
  )
}
