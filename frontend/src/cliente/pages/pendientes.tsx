// «Pendientes»: las tareas agrupadas por cuándo tocan (atrasadas, hoy, esta semana, más adelante,
// sin fecha), los mensajes que piden respuesta (con el borrador) y, aparte, los asuntos en curso
// con lo que sigue en cada uno (los subasuntos van dentro de su asunto: el viaje con sus estadías).
// Completar es un toque; lo demás (editar, unir, descartar) queda en la consola o en el asistente.
import { useMemo, useState } from "react"
import { useSearchParams } from "react-router-dom"
import { fetchAsuntos } from "@/data/asuntos"
import { fetchRespuestas } from "@/data/respuestas"
import { fetchTareas } from "@/data/tareas"
import { useAsync } from "@/lib/use-async"
import { cn } from "@/lib/utils"
import { arbolDeAsuntos } from "../arbol"
import { NodoFila } from "../asuntos"
import { agruparTareas, GRUPO_TITULO, hoyIso } from "../dias"
import { describirArbol, usePantalla } from "../pantalla"
import { useRecarga } from "../recarga"
import { FilaRespuesta } from "../respuestas"
import { Cargando, ErrorCarga, FilaTarea, Lista, Seccion, Vacio } from "../ui"

type Vista = "tareas" | "responder" | "asuntos"

const VISTAS: Vista[] = ["tareas", "responder", "asuntos"]
const TITULO_VISTA: Record<Vista, string> = { tareas: "Tareas", responder: "Responder", asuntos: "Asuntos" }

function vistaInicial(v: string | null): Vista {
  return v === "asuntos" || v === "responder" ? v : "tareas"
}

export function PendientesPage() {
  const hoy = hoyIso()
  const { version } = useRecarga()
  const [params] = useSearchParams()
  const [vista, setVista] = useState<Vista>(() => vistaInicial(params.get("vista")))
  const [quitadas, setQuitadas] = useState<Set<number>>(new Set())
  const tareas = useAsync(() => fetchTareas({ status: "pendiente" }), [version])
  const asuntos = useAsync(() => fetchAsuntos({ statuses: ["abierto", "candidato"], limit: 300 }), [version])
  const respuestas = useAsync(fetchRespuestas, [version])
  const [respondidas, setRespondidas] = useState<Set<number>>(new Set())
  const porResponder = useMemo(
    () => (respuestas.data ?? []).filter((r) => !respondidas.has(r.id)),
    [respuestas.data, respondidas],
  )

  const grupos = useMemo(
    () =>
      agruparTareas(
        (tareas.data ?? []).filter((t) => !quitadas.has(t.id)),
        hoy,
      ),
    [tareas.data, quitadas, hoy],
  )
  const total = grupos.reduce((n, g) => n + g.tareas.length, 0)

  const enCurso = useMemo(() => {
    const vivos = (asuntos.data?.items ?? []).filter((a) => !a.silencedAt)
    const abiertos = new Set(vivos.filter((a) => a.status === "abierto").map((a) => a.id))
    // Un candidato solo aparece como subasunto de algo en curso (la reserva dentro del viaje).
    return arbolDeAsuntos(
      vivos.filter((a) => a.status === "abierto" || (a.parentId != null && abiertos.has(a.parentId))),
    )
  }, [asuntos.data])

  usePantalla(
    useMemo(() => {
      if (vista === "asuntos")
        return enCurso.length > 0 ? `la lista de asuntos en curso:\n${describirArbol(enCurso)}` : ""
      if (vista === "responder") {
        const filas = porResponder.slice(0, 25).map((r) => `- ${r.de} («${r.donde}»): ${r.pide}`)
        return filas.length > 0 ? `los mensajes por responder:\n${filas.join("\n")}` : ""
      }
      const lineas = grupos
        .filter((g) => g.tareas.length > 0)
        .flatMap((g) => [
          `${GRUPO_TITULO[g.grupo]}:`,
          ...g.tareas.slice(0, 25).map((t) => `- «${t.title}» (tarea ${t.id})`),
        ])
      return lineas.length > 0 ? `la lista de tareas pendientes:\n${lineas.join("\n")}` : ""
    }, [vista, enCurso, grupos, porResponder]),
  )

  const onCambio = (id: number, hecha: boolean) =>
    setQuitadas((prev) => {
      const next = new Set(prev)
      if (hecha) next.add(id)
      else next.delete(id)
      return next
    })

  const cuentas: Record<Vista, number | null> = {
    tareas: tareas.data ? total : null,
    responder: respuestas.data ? porResponder.length : null,
    asuntos: asuntos.data ? enCurso.length : null,
  }

  const onRespuesta = (id: number, quitada: boolean) =>
    setRespondidas((prev) => {
      const next = new Set(prev)
      if (quitada) next.add(id)
      else next.delete(id)
      return next
    })

  return (
    <div className="mx-auto max-w-2xl space-y-7">
      <header className="space-y-4">
        <h1 className="text-[32px] leading-none font-black tracking-tight">Pendientes</h1>
        <div className="c-caja grid grid-cols-3 gap-1 bg-c-sup p-1" role="tablist">
          {VISTAS.map((v) => (
            <button
              key={v}
              type="button"
              role="tab"
              aria-selected={vista === v}
              onClick={() => setVista(v)}
              className={cn(
                "h-10 rounded-[4px] border-2 text-[15px] font-extrabold transition-colors",
                vista === v ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent text-c-tenue",
              )}
            >
              {TITULO_VISTA[v]}
              <span className="ml-1.5 font-normal tabular-nums">{cuentas[v] ?? ""}</span>
            </button>
          ))}
        </div>
      </header>

      {vista === "tareas" ? (
        tareas.error ? (
          <ErrorCarga mensaje={tareas.error} reintentar={tareas.reload} />
        ) : !tareas.data ? (
          <Cargando filas={5} />
        ) : grupos.length === 0 ? (
          <Vacio>No hay tareas pendientes. Con el botón + se anota una nueva.</Vacio>
        ) : (
          grupos.map((g) => (
            <Seccion key={g.grupo} titulo={GRUPO_TITULO[g.grupo]} cuenta={g.tareas.length}>
              <Lista>
                {g.tareas.map((t) => (
                  <FilaTarea key={t.id} t={t} hoy={hoy} onCambio={onCambio} conPlazo={g.grupo !== "hoy"} />
                ))}
              </Lista>
            </Seccion>
          ))
        )
      ) : vista === "responder" ? (
        respuestas.error ? (
          <ErrorCarga mensaje={respuestas.error} reintentar={respuestas.reload} />
        ) : !respuestas.data ? (
          <Cargando filas={3} />
        ) : porResponder.length === 0 ? (
          <Vacio>No hay mensajes esperando tu respuesta.</Vacio>
        ) : (
          <Lista>
            {porResponder.map((r) => (
              <FilaRespuesta key={r.id} r={r} onQuitada={onRespuesta} />
            ))}
          </Lista>
        )
      ) : asuntos.error ? (
        <ErrorCarga mensaje={asuntos.error} reintentar={asuntos.reload} />
      ) : !asuntos.data ? (
        <Cargando filas={5} />
      ) : enCurso.length === 0 ? (
        <Vacio>No hay asuntos en curso.</Vacio>
      ) : (
        <Lista>
          {enCurso.map((n) => (
            <NodoFila key={n.asunto.id} n={n} hoy={hoy} />
          ))}
        </Lista>
      )}
    </div>
  )
}
