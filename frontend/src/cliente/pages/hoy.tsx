// «Hoy»: lo que hace falta al abrir la app, en orden de urgencia. El día como línea de tiempo (con
// la hora de salir y la marca de ahora; lo que ya terminó se va), lo atrasado y lo de hoy, la plata que quedó colgando, lo
// que toca comprar, los avisos nuevos y mañana. Cada bloque carga por su cuenta: si una fuente falla, el resto se ve.
import { useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { fetchPendingPayments } from "@/data/finance"
import { fetchNotifications } from "@/data/notifications"
import { fetchTareas } from "@/data/tareas"
import { fetchTransportPlan } from "@/data/transport"
import { legKey, legsByEvent } from "@/lib/transport"
import { useAsync } from "@/lib/use-async"
import {
  agruparTareas,
  ciudadDeZona,
  enlaceEnApp,
  enOtraZona,
  eventosDelDia,
  hoyIso,
  sumarDias,
  zonaActual,
} from "../dias"
import { fetchEventosEnZona } from "../eventos"
import { fetchInventario, listaDeCompras, porQue } from "../inventario"
import { lineaDelDia } from "../linea"
import { useRecarga } from "../recarga"
import { deEvento, usePreparativos } from "../usePreparativos"
import { Cargando, ErrorCarga, FilaEnlace, FilaPago, FilaTarea, LineaDia, Lista, Pastilla, Seccion, Vacio } from "../ui"

const DIAS = ["Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"]
const MESES = [
  "enero",
  "febrero",
  "marzo",
  "abril",
  "mayo",
  "junio",
  "julio",
  "agosto",
  "septiembre",
  "octubre",
  "noviembre",
  "diciembre",
]

function ahoraHHMM(): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: zonaActual(),
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date())
}

function plural(n: number, uno: string, varios: string): string {
  return `${n} ${n === 1 ? uno : varios}`
}

function marcador(set: (f: (prev: Set<number>) => Set<number>) => void) {
  return (id: number, fuera: boolean) =>
    set((prev) => {
      const next = new Set(prev)
      if (fuera) next.add(id)
      else next.delete(id)
      return next
    })
}

export function HoyPage() {
  const hoy = hoyIso()
  const manana = sumarDias(hoy, 1)
  const { version } = useRecarga()
  const eventos = useAsync(() => fetchEventosEnZona(), [version])
  const plan = useAsync(() => fetchTransportPlan(hoy), [hoy])
  const tareas = useAsync(() => fetchTareas({ status: "pendiente" }), [version])
  const pagos = useAsync(() => fetchPendingPayments(30), [version])
  const avisos = useAsync(fetchNotifications, [version])
  const inventario = useAsync(fetchInventario, [version])
  const prep = usePreparativos()
  const [quitadas, setQuitadas] = useState<Set<number>>(new Set())
  const [resueltos, setResueltos] = useState<Set<number>>(new Set())

  const legs = useMemo(() => legsByEvent(plan.data?.legs ?? []), [plan.data])
  const deHoy = useMemo(() => eventosDelDia(eventos.data ?? [], hoy), [eventos.data, hoy])
  const deManana = useMemo(() => eventosDelDia(eventos.data ?? [], manana), [eventos.data, manana])
  // La hora avanza sola con la pantalla abierta: lo que termina se va sin tener que recargar.
  const [ahora, setAhora] = useState(ahoraHHMM)
  useEffect(() => {
    const id = window.setInterval(() => setAhora(ahoraHHMM()), 30_000)
    return () => window.clearInterval(id)
  }, [])
  const lineaHoy = useMemo(
    () => lineaDelDia(deHoy, (e) => legs.get(legKey({ eventId: e.id, date: hoy })), ahora, { sinTerminados: true }),
    [deHoy, legs, hoy, ahora],
  )
  const quedanHoy = lineaHoy.todoElDia.length + lineaHoy.items.filter((it) => it.tipo === "evento").length
  const lineaManana = useMemo(
    () => lineaDelDia(deManana, (e) => legs.get(legKey({ eventId: e.id, date: manana })), null),
    [deManana, legs, manana],
  )

  const grupos = useMemo(
    () =>
      agruparTareas(
        (tareas.data ?? []).filter((t) => !quitadas.has(t.id)),
        hoy,
      ),
    [tareas.data, quitadas, hoy],
  )
  const atrasadas = grupos.find((g) => g.grupo === "vencidas")?.tareas ?? []
  const paraHoy = grupos.find((g) => g.grupo === "hoy")?.tareas ?? []
  const pagosVivos = (pagos.data ?? []).filter((p) => !resueltos.has(p.id))
  const porComprar = useMemo(
    () => listaDeCompras(inventario.data?.cosas ?? [], inventario.data?.colecciones ?? []),
    [inventario.data],
  )
  const nuevos = (avisos.data?.items ?? []).filter((n) => n.audience === "personal" && !n.readAt).slice(0, 3)

  const [y, m, d] = hoy.split("-").map(Number)
  const dow = new Date(Date.UTC(y, m - 1, d)).getUTCDay()
  const porHacer = paraHoy.length + atrasadas.length
  const resumen = [
    eventos.data
      ? quedanHoy
        ? plural(quedanHoy, "cosa en la agenda", "cosas en la agenda")
        : deHoy.length
          ? "Ya pasó todo lo de la agenda"
          : "Agenda libre"
      : null,
    tareas.data && porHacer > 0 ? plural(porHacer, "tarea por hacer", "tareas por hacer") : null,
    pagosVivos.length ? plural(pagosVivos.length, "pago por resolver", "pagos por resolver") : null,
  ].filter(Boolean)

  return (
    <div className="space-y-8">
      <header className="c-caja flex items-stretch overflow-hidden bg-c-amarillo text-c-sobre">
        <div className="c-cond flex w-[104px] shrink-0 items-center justify-center border-r-[2.5px] border-c-borde bg-c-sup px-2 text-c-tinta">
          <span className="text-[68px] leading-none font-black">{d}</span>
        </div>
        <div className="min-w-0 flex-1 px-4 py-3.5">
          <h1 className="text-[26px] leading-tight font-black tracking-tight">
            {DIAS[dow]} {d} de {MESES[m - 1]}
          </h1>
          {resumen.length ? <p className="mt-1 text-[15px] font-semibold">{resumen.join(", ")}.</p> : null}
          {enOtraZona() ? (
            <p className="mt-1 text-[13px] font-bold">Horas en hora de {ciudadDeZona(zonaActual())}</p>
          ) : null}
        </div>
      </header>

      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-8 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)] lg:grid-rows-[auto_1fr]">
        <div className="space-y-8 lg:col-start-1 lg:row-start-1">
          <Seccion titulo="Tu día" accion={{ texto: "Ver agenda", to: "/app/agenda" }}>
            {eventos.error ? (
              <ErrorCarga mensaje={eventos.error} reintentar={eventos.reload} />
            ) : !eventos.data ? (
              <Cargando />
            ) : (
              <LineaDia
                linea={lineaHoy}
                vacio={deHoy.length ? "Ya pasó todo lo de hoy." : "No hay nada agendado para hoy."}
                preparativos={(e) => deEvento(prep.items, e.id, hoy)}
              />
            )}
          </Seccion>
        </div>
        <div className="space-y-8 lg:col-start-2 lg:row-span-2 lg:row-start-1">
          {tareas.error ? (
            <ErrorCarga mensaje={tareas.error} reintentar={tareas.reload} />
          ) : !tareas.data ? (
            <Cargando filas={2} />
          ) : (
            <>
              {atrasadas.length > 0 ? (
                <Seccion
                  titulo="Atrasadas"
                  cuenta={atrasadas.length}
                  accion={{ texto: "Ver todas", to: "/app/pendientes" }}
                >
                  <Lista>
                    {atrasadas.slice(0, 4).map((t) => (
                      <FilaTarea key={t.id} t={t} hoy={hoy} onCambio={marcador(setQuitadas)} />
                    ))}
                  </Lista>
                  {atrasadas.length > 4 ? (
                    <Link
                      to="/app/pendientes"
                      className="block text-[15px] font-bold underline decoration-2 underline-offset-4"
                    >
                      {plural(atrasadas.length - 4, "atrasada más", "atrasadas más")}
                    </Link>
                  ) : null}
                </Seccion>
              ) : null}
              <Seccion
                titulo="Para hoy"
                cuenta={paraHoy.length}
                accion={atrasadas.length ? undefined : { texto: "Ver todas", to: "/app/pendientes" }}
              >
                {paraHoy.length === 0 ? (
                  <Vacio>No hay tareas para hoy.</Vacio>
                ) : (
                  <Lista>
                    {paraHoy.map((t) => (
                      <FilaTarea key={t.id} t={t} hoy={hoy} onCambio={marcador(setQuitadas)} conPlazo={false} />
                    ))}
                  </Lista>
                )}
              </Seccion>
            </>
          )}

          {pagosVivos.length > 0 ? (
            <Seccion
              titulo="Pagos por resolver"
              cuenta={pagosVivos.length}
              accion={{ texto: "Ver plata", to: "/app/plata" }}
            >
              <Lista>
                {pagosVivos.slice(0, 3).map((p) => (
                  <FilaPago key={p.id} p={p} onResuelto={marcador(setResueltos)} />
                ))}
              </Lista>
            </Seccion>
          ) : null}

          {porComprar.length > 0 ? (
            <Seccion
              titulo="Por comprar"
              cuenta={porComprar.length}
              accion={{ texto: "Ver lista", to: "/app/inventario" }}
            >
              <Lista>
                {porComprar.slice(0, 4).map((c) => {
                  const motivo = porQue(c, hoy)
                  return (
                    <Link
                      key={c.id}
                      to="/app/inventario"
                      className="flex items-center gap-3 px-4 py-3 hover:bg-c-suave"
                    >
                      <span className="min-w-0 flex-1 truncate text-[16px] font-bold">{c.nombre}</span>
                      {motivo ? (
                        <Pastilla tono={motivo.tono === "firme" ? "hoy" : "neutro"}>{motivo.texto}</Pastilla>
                      ) : null}
                    </Link>
                  )
                })}
              </Lista>
              {porComprar.length > 4 ? (
                <Link
                  to="/app/inventario"
                  className="block text-[15px] font-bold underline decoration-2 underline-offset-4"
                >
                  {plural(porComprar.length - 4, "cosa más", "cosas más")}
                </Link>
              ) : null}
            </Seccion>
          ) : null}

          {nuevos.length > 0 ? (
            <Seccion titulo="Avisos nuevos" cuenta={nuevos.length} accion={{ texto: "Ver todos", to: "/app/avisos" }}>
              <Lista>
                {nuevos.map((n) => (
                  <FilaEnlace
                    key={n.id}
                    to={enlaceEnApp(n.deepLink) ?? "/app/avisos"}
                    titulo={n.title}
                    detalle={n.body}
                    nuevo
                  />
                ))}
              </Lista>
            </Seccion>
          ) : null}
        </div>
        <div className="lg:col-start-1 lg:row-start-2">
          <Seccion titulo="Mañana">
            {!eventos.data ? (
              <Cargando filas={1} />
            ) : (
              <LineaDia
                linea={lineaManana}
                vacio="Mañana está libre."
                preparativos={(e) => deEvento(prep.items, e.id, manana)}
              />
            )}
          </Seccion>
        </div>
      </div>
    </div>
  )
}
