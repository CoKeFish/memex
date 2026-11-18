// «Agenda»: los próximos días, cada uno como su línea de tiempo, con la hora de salir cuando hay
// plan de viaje. Por default solo lo propio (confirmado o por confirmar); las convocatorias se
// suman con un toque y la elección se recuerda en el dispositivo. De las convocatorias entran las
// virtuales y las de tu zona; las presenciales de otras partes quedan a un toque más. Los días
// libres se juntan en una línea para no estirar la lista.
import { Fragment, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { fetchTransportPlanHorizon } from "@/data/transport"
import { legKey, legsByEvent } from "@/lib/transport"
import { useAsync } from "@/lib/use-async"
import { cn } from "@/lib/utils"
import {
  ciudadDeZona,
  enOtraZona,
  esLejana,
  eventosDelDia,
  fechaCorta,
  hoyIso,
  nombreDia,
  sumarDias,
  zonaActual,
} from "../dias"
import { fetchEventosEnZona } from "../eventos"
import { lineaDelDia } from "../linea"
import { useRecarga } from "../recarga"
import { deEvento, usePreparativos } from "../usePreparativos"
import { Cargando, ErrorCarga, LineaDia, Vacio } from "../ui"

const CLAVE_ANUNCIOS = "memex:app:agenda:anuncios"
const PASO = 14

function leerAnuncios(): boolean {
  try {
    return localStorage.getItem(CLAVE_ANUNCIOS) === "1"
  } catch {
    return false
  }
}

function ahoraHHMM(): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: zonaActual(),
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date())
}

type Bloque = { tipo: "dia"; dia: string } | { tipo: "libres"; desde: string; hasta: string; n: number }

export function AgendaPage() {
  const hoy = hoyIso()
  const { version } = useRecarga()
  const [conAnuncios, setConAnuncios] = useState(leerAnuncios)
  const [conLejanas, setConLejanas] = useState(false)
  const [dias, setDias] = useState(PASO)
  const prep = usePreparativos()
  const eventos = useAsync(() => fetchEventosEnZona(), [version])
  const plan = useAsync(() => fetchTransportPlanHorizon(hoy), [hoy])
  const legs = useMemo(() => legsByEvent(plan.data?.legs ?? []), [plan.data])

  const { porDia, bloques, lejanas } = useMemo(() => {
    const all = eventos.data ?? []
    const map = new Map<string, ReturnType<typeof eventosDelDia>>()
    const out: Bloque[] = []
    const lejos = new Set<number>()
    for (let i = 0; i < dias; i++) {
      const dia = sumarDias(hoy, i)
      const es = eventosDelDia(all, dia, conAnuncios, conLejanas)
      for (const e of eventosDelDia(all, dia, true, true)) if (esLejana(e)) lejos.add(e.id)
      map.set(dia, es)
      const prev = out.at(-1)
      if (es.length === 0 && i > 0) {
        if (prev?.tipo === "libres") {
          prev.hasta = dia
          prev.n += 1
        } else out.push({ tipo: "libres", desde: dia, hasta: dia, n: 1 })
      } else out.push({ tipo: "dia", dia })
    }
    return { porDia: map, bloques: out, lejanas: lejos.size }
  }, [eventos.data, hoy, dias, conAnuncios, conLejanas])

  function alternar() {
    const v = !conAnuncios
    setConAnuncios(v)
    try {
      localStorage.setItem(CLAVE_ANUNCIOS, v ? "1" : "0")
    } catch {
      // sin almacenamiento: solo dura esta visita
    }
  }

  const ahora = ahoraHHMM()
  const nada = [...porDia.values()].every((es) => es.length === 0)

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-x-3 gap-y-4">
        <div>
          <h1 className="text-[32px] leading-none font-black tracking-tight">Agenda</h1>
          <p className="mt-1 text-[15px] font-semibold text-c-tenue">
            Los próximos {dias} días{enOtraZona() ? `, en hora de ${ciudadDeZona(zonaActual())}` : ""}
          </p>
          <Link
            to="/app/preparativos"
            className="mt-1 inline-block text-[14px] font-bold underline decoration-2 underline-offset-4"
          >
            Todos los preparativos
          </Link>
          <Link
            to="/app/mapa"
            className="mt-1 ml-4 inline-block text-[14px] font-bold underline decoration-2 underline-offset-4"
          >
            Ver en el mapa
          </Link>
        </div>
        <div
          className="c-caja grid w-full grid-cols-2 gap-1 bg-c-sup p-1 text-[14px] sm:w-auto"
          role="group"
          aria-label="Qué mostrar"
        >
          {[
            { v: false, label: "Lo mío" },
            { v: true, label: "Con convocatorias" },
          ].map((o) => (
            <button
              key={o.label}
              type="button"
              aria-pressed={conAnuncios === o.v}
              onClick={() => (conAnuncios === o.v ? null : alternar())}
              className={cn(
                "h-9 rounded-[4px] border-2 px-3 font-bold whitespace-nowrap transition-colors",
                conAnuncios === o.v ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent text-c-tenue",
              )}
            >
              {o.label}
            </button>
          ))}
        </div>
      </header>

      {conAnuncios && lejanas > 0 ? (
        <p className="text-[14px] font-semibold text-c-tenue">
          {conLejanas
            ? "Incluye las presenciales fuera de tu zona. "
            : "Solo las virtuales y las de tu zona. "}
          <button
            type="button"
            aria-pressed={conLejanas}
            onClick={() => setConLejanas((v) => !v)}
            className="font-bold text-c-tinta underline decoration-2 underline-offset-4"
          >
            {conLejanas
              ? "Ocultarlas"
              : `Ver también ${lejanas} de otras partes`}
          </button>
        </p>
      ) : null}

      {eventos.error ? (
        <ErrorCarga mensaje={eventos.error} reintentar={eventos.reload} />
      ) : !eventos.data ? (
        <Cargando filas={5} />
      ) : nada ? (
        <Vacio>No hay nada agendado en estos días.</Vacio>
      ) : (
        <div className="space-y-6">
          {bloques.map((b) => (
            <Fragment key={b.tipo === "dia" ? b.dia : `libres-${b.desde}`}>
              {b.tipo === "libres" ? (
                <p className="rounded-[6px] border-2 border-dashed border-c-borde px-3 py-2 text-[14px] font-semibold text-c-tenue">
                  {b.n === 1
                    ? `${nombreDia(b.desde, hoy)}: libre`
                    : `Del ${fechaCorta(b.desde)} al ${fechaCorta(b.hasta)}: ${b.n} días libres`}
                </p>
              ) : (
                <section className="space-y-2.5">
                  <h2 className="flex items-center gap-2 text-[19px] font-extrabold tracking-tight">
                    {b.dia === hoy ? (
                      <span className="rounded-full border-2 border-c-borde bg-c-amarillo px-2 text-[13px] font-extrabold text-c-sobre">
                        Hoy
                      </span>
                    ) : null}
                    {b.dia === hoy ? fechaCorta(b.dia) : nombreDia(b.dia, hoy)}
                  </h2>
                  <LineaDia
                    linea={lineaDelDia(
                      porDia.get(b.dia) ?? [],
                      (e) => legs.get(legKey({ eventId: e.id, date: b.dia })),
                      b.dia === hoy ? ahora : null,
                    )}
                    vacio="Libre."
                    preparativos={(e) => deEvento(prep.items, e.id, b.dia)}
                  />
                </section>
              )}
            </Fragment>
          ))}
          <button
            type="button"
            onClick={() => setDias((d) => d + PASO)}
            className="c-boton h-12 w-full bg-c-sup text-[15px] font-extrabold"
          >
            Ver dos semanas más
          </button>
        </div>
      )}
    </div>
  )
}
