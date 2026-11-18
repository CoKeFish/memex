// «Preparativos»: todo lo que hay que hacer antes de lo que viene, agrupado por cuándo avisa
// (ahora, esta noche, mañana, más adelante), y las reglas propias («cada clase de inglés: cargar la
// tablet la noche antes»). VISTA PREVIA con datos de ejemplo sobre la agenda real.
import { useState } from "react"
import { Repeat, Trash2 } from "lucide-react"
import { borrarRegla, guardarRegla, reglasPreparativos, usePreparativosVersion } from "@/data/preparativos"
import { agruparPorVentana, MOMENTO_LABEL, VENTANA_TITULO } from "@/lib/preparativos"
import { cn } from "@/lib/utils"
import { PanelAlarmas } from "../alarmas"
import { AvisoVistaPrevia, FilaPreparativo } from "../preparativos"
import { usePreparativos } from "../usePreparativos"
import { Cargando, ErrorCarga, Lista, Seccion, Vacio } from "../ui"

function ahoraIso(): string {
  const p = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Bogota",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date())
  const g = (t: string) => p.find((x) => x.type === t)?.value ?? "00"
  return `${g("year")}-${g("month")}-${g("day")}T${g("hour")}:${g("minute")}:00-05:00`
}

export function PreparativosPage() {
  usePreparativosVersion()
  const { items, error, reload } = usePreparativos()
  const grupos = items ? agruparPorVentana(items, ahoraIso()) : []
  const reglas = reglasPreparativos()
  const listos = (items ?? []).filter((p) => p.estado === "listo").length
  const [todos, setTodos] = useState(false)

  return (
    <div className="mx-auto max-w-2xl space-y-7">
      <header>
        <h1 className="text-[32px] leading-none font-black tracking-tight">Preparativos</h1>
        <p className="mt-1 text-[15px] font-semibold text-c-tenue">
          Lo que hay que hacer antes de lo que viene{items ? `, ${listos} ya listos` : ""}.
        </p>
      </header>

      <AvisoVistaPrevia />
      <PanelAlarmas />

      {error ? (
        <ErrorCarga mensaje={error} reintentar={reload} />
      ) : !items ? (
        <Cargando filas={4} />
      ) : grupos.length === 0 ? (
        <Vacio>Nada para preparar en las próximas dos semanas.</Vacio>
      ) : (
        grupos.map((g) => (
          <Seccion key={g.ventana} titulo={VENTANA_TITULO[g.ventana]} cuenta={g.items.length}>
            <Lista>
              {(g.ventana === "luego" && !todos ? g.items.slice(0, 6) : g.items).map((p) => (
                <FilaPreparativo key={p.id} p={p} />
              ))}
            </Lista>
            {g.ventana === "luego" && !todos && g.items.length > 6 ? (
              <button
                type="button"
                onClick={() => setTodos(true)}
                className="c-boton h-11 w-full bg-c-sup text-[15px] font-extrabold"
              >
                Ver {g.items.length - 6} más
              </button>
            ) : null}
          </Seccion>
        ))
      )}

      <Seccion titulo="Tus reglas" cuenta={reglas.filter((r) => r.activa).length}>
        {reglas.length === 0 ? (
          <Vacio>Sin reglas. Desde cualquier evento, «Repetirlo para cada…» convierte un preparativo en regla.</Vacio>
        ) : (
          <Lista>
            {reglas.map((r) => (
              <div key={r.id} className={cn("flex items-start gap-3 px-4 py-3.5", !r.activa && "opacity-70")}>
                <Repeat className="mt-1 size-5 shrink-0" aria-hidden />
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="text-[17px] leading-snug font-bold">{r.texto}</p>
                  <p className="text-[14px] font-medium text-c-tenue">
                    {r.descripcion}, {MOMENTO_LABEL[r.momento].toLowerCase()}
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={r.activa}
                  aria-label={`${r.activa ? "Pausar" : "Activar"}: ${r.texto}`}
                  onClick={() => guardarRegla({ ...r, activa: !r.activa })}
                  className={cn(
                    "c-boton h-9 shrink-0 px-3 text-[14px] font-extrabold",
                    r.activa ? "bg-c-tinta text-c-sup" : "bg-c-sup",
                  )}
                >
                  {r.activa ? "Activa" : "Pausada"}
                </button>
                <button
                  type="button"
                  aria-label={`Borrar regla: ${r.texto}`}
                  onClick={() => borrarRegla(r.id)}
                  className="inline-flex size-9 shrink-0 items-center justify-center rounded-[6px] border-2 border-transparent text-c-tenue hover:border-c-borde"
                >
                  <Trash2 className="size-4" />
                </button>
              </div>
            ))}
          </Lista>
        )}
      </Seccion>
    </div>
  )
}
