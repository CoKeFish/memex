// Las respuestas del asistente con forma: cuando consultó la agenda, las tareas, la plata o un
// asunto, la app no muestra su texto plano sino la MISMA vista de su pantalla (la cartelera del
// día, las filas de tareas que se completan con un toque, los movimientos, la ficha del asunto).
// La vista llega como filtros (`assistant/vistas.py`, derivados del comando que corrió) y los
// datos se piden aquí, frescos: lo que se ve es lo que hay, no lo que el modelo transcribió.
import { useMemo, useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import { ArrowRight } from "lucide-react"
import { fetchAsuntoStory } from "@/data/asuntos"
import { fetchEventosEnZona } from "./eventos"
import { fetchFinanceTransactions, fetchPendingPayments } from "@/data/finance"
import { fetchTareas } from "@/data/tareas"
import { CATEGORY_LABEL } from "@/lib/finance"
import { expenseOf } from "@/lib/finance-period"
import { money } from "@/lib/money"
import { useAsync } from "@/lib/use-async"
import type { ExpenseCategory } from "@/types/domain"
import { arbolDeAsuntos } from "./arbol"
import { NodoFila } from "./asuntos"
import { eventosDelDia, fechaCorta, hoyIso, nombreDia, sumarDias } from "./dias"
import type { VistaAsistente } from "./datos"
import { lineaDelDia } from "./linea"
import { Cargando, ErrorCarga, FilaMovimiento, FilaPago, FilaTarea, LineaDia, Lista, Vacio } from "./ui"

const MAX_DIAS = 14
const MAX_FILAS = 12

function Marco({ titulo, ver, children }: { titulo: string; ver?: string; children: ReactNode }) {
  return (
    <section className="space-y-2.5">
      <div className="flex items-baseline gap-2">
        <h3 className="text-[16px] font-extrabold tracking-tight">{titulo}</h3>
        {ver ? (
          <Link
            to={ver}
            className="ml-auto inline-flex items-center gap-1 text-[14px] font-bold underline decoration-2 underline-offset-4"
          >
            Abrir
            <ArrowRight className="size-3.5" aria-hidden />
          </Link>
        ) : null}
      </div>
      {children}
    </section>
  )
}

function diasDe(desde: string | null, hasta: string | null, hoy: string): string[] {
  const d0 = desde ?? hoy
  const d1 = hasta && hasta >= d0 ? hasta : desde ? d0 : sumarDias(d0, 6)
  const out: string[] = []
  for (let d = d0; d <= d1 && out.length < MAX_DIAS; d = sumarDias(d, 1)) out.push(d)
  return out
}

function VistaAgenda({ desde, hasta }: { desde: string | null; hasta: string | null }) {
  const hoy = hoyIso()
  const eventos = useAsync(() => fetchEventosEnZona(), [])
  const [conAnuncios, setConAnuncios] = useState(false)
  const dias = useMemo(() => diasDe(desde, hasta, hoy), [desde, hasta, hoy])
  const titulo =
    dias.length === 1
      ? `Agenda de ${nombreDia(dias[0], hoy).toLowerCase()}`
      : `Agenda del ${fechaCorta(dias[0])} al ${fechaCorta(dias[dias.length - 1])}`
  if (eventos.error) return <ErrorCarga mensaje={eventos.error} reintentar={eventos.reload} />
  if (!eventos.data) return <Cargando filas={2} />
  const all = eventos.data
  // Las convocatorias (eventos abiertos, no compromisos) van aparte, como en la Agenda: el
  // asistente a veces las nombra, así que quedan a un toque.
  const extra = dias.reduce((n, dia) => n + eventosDelDia(all, dia, true).length - eventosDelDia(all, dia).length, 0)
  return (
    <Marco titulo={titulo} ver="/app/agenda">
      <div className="space-y-4">
        {dias.map((dia) => (
          <div key={dia} className="space-y-2">
            {dias.length > 1 ? <p className="text-[15px] font-extrabold">{nombreDia(dia, hoy)}</p> : null}
            <LineaDia linea={lineaDelDia(eventosDelDia(all, dia, conAnuncios), () => undefined, null)} vacio="Libre." />
          </div>
        ))}
      </div>
      {extra > 0 ? (
        <button
          type="button"
          aria-pressed={conAnuncios}
          onClick={() => setConAnuncios((v) => !v)}
          className="text-[14px] font-bold underline decoration-2 underline-offset-4"
        >
          {conAnuncios ? "Ocultar convocatorias" : `Ver también ${extra} convocatoria${extra === 1 ? "" : "s"}`}
        </button>
      ) : null}
    </Marco>
  )
}

function VistaTareas({ v }: { v: Extract<VistaAsistente, { tipo: "tareas" }> }) {
  const hoy = hoyIso()
  const [quitadas, setQuitadas] = useState<Set<number>>(new Set())
  const tareas = useAsync(
    () => fetchTareas({ status: v.estado ?? "pendiente", overdue: v.vencidas, q: v.q ?? undefined }),
    [v.estado, v.vencidas, v.q],
  )
  if (tareas.error) return <ErrorCarga mensaje={tareas.error} reintentar={tareas.reload} />
  if (!tareas.data) return <Cargando filas={2} />
  const asuntoId = v.asunto && /^\d+$/.test(v.asunto) ? Number(v.asunto) : null
  const filas = tareas.data
    .filter((t) => !v.hasta || (t.dueOn != null && t.dueOn <= v.hasta))
    .filter((t) => asuntoId == null || t.asuntoId === asuntoId)
    .filter((t) => !quitadas.has(t.id))
  const titulo = v.vencidas ? "Tareas atrasadas" : v.hasta ? `Tareas hasta el ${fechaCorta(v.hasta)}` : "Tareas"
  return (
    <Marco titulo={titulo} ver="/app/pendientes">
      {filas.length === 0 ? (
        <Vacio>No hay tareas así.</Vacio>
      ) : (
        <Lista>
          {filas.slice(0, MAX_FILAS).map((t) => (
            <FilaTarea
              key={t.id}
              t={t}
              hoy={hoy}
              onCambio={(id, hecha) =>
                setQuitadas((prev) => {
                  const next = new Set(prev)
                  if (hecha) next.add(id)
                  else next.delete(id)
                  return next
                })
              }
            />
          ))}
        </Lista>
      )}
      {filas.length > MAX_FILAS ? (
        <p className="text-[14px] font-medium text-c-tenue">Y {filas.length - MAX_FILAS} más.</p>
      ) : null}
    </Marco>
  )
}

function VistaMovimientos({ v }: { v: Extract<VistaAsistente, { tipo: "movimientos" }> }) {
  const hoy = hoyIso()
  const desde = v.desde ?? `${hoy.slice(0, 7)}-01`
  const movs = useAsync(
    () =>
      fetchFinanceTransactions({
        since: desde,
        until: v.hasta ? sumarDias(v.hasta, 1) : undefined,
        direction: v.direccion === "ingreso" || v.direccion === "egreso" ? v.direccion : undefined,
        max: 1000,
      }),
    [desde, v.hasta, v.direccion],
  )
  if (movs.error) return <ErrorCarga mensaje={movs.error} reintentar={movs.reload} />
  if (!movs.data) return <Cargando filas={3} />
  const q = (v.q ?? "").toLowerCase()
  const filas = movs.data
    .filter((t) => !q || `${t.merchant} ${t.product ?? ""}`.toLowerCase().includes(q))
    .filter((t) => !v.categoria || t.category === v.categoria)
    .sort((a, b) => (a.occurredOn < b.occurredOn ? 1 : -1))
  const porMoneda = new Map<string, number>()
  for (const t of filas) porMoneda.set(t.currency, (porMoneda.get(t.currency) ?? 0) + expenseOf(t))
  const que = v.categoria
    ? (CATEGORY_LABEL[v.categoria as ExpenseCategory] ?? v.categoria)
    : v.q
      ? `«${v.q}»`
      : "Movimientos"
  return (
    <Marco titulo={`${que} desde el ${fechaCorta(desde)}`} ver="/app/plata">
      {filas.length === 0 ? (
        <Vacio>No hay movimientos así.</Vacio>
      ) : (
        <>
          <div className="flex flex-wrap gap-2">
            {[...porMoneda.entries()]
              .filter(([, n]) => n !== 0)
              .map(([moneda, n]) => (
                <span
                  key={moneda}
                  className="c-cond rounded-[6px] border-2 border-c-borde bg-c-amarillo px-2 py-0.5 text-[18px] font-extrabold text-c-sobre"
                >
                  Gastado {money(n, moneda)}
                </span>
              ))}
          </div>
          <Lista>
            {filas.slice(0, MAX_FILAS).map((t) => (
              <FilaMovimiento key={t.id} t={t} />
            ))}
          </Lista>
          {filas.length > MAX_FILAS ? (
            <p className="text-[14px] font-medium text-c-tenue">Y {filas.length - MAX_FILAS} más.</p>
          ) : null}
        </>
      )}
    </Marco>
  )
}

function VistaPagos() {
  const [resueltos, setResueltos] = useState<Set<number>>(new Set())
  const pagos = useAsync(() => fetchPendingPayments(30), [])
  if (pagos.error) return <ErrorCarga mensaje={pagos.error} reintentar={pagos.reload} />
  if (!pagos.data) return <Cargando filas={2} />
  const filas = pagos.data.filter((p) => !resueltos.has(p.id))
  return (
    <Marco titulo="Pagos por regularizar" ver="/app/plata">
      {filas.length === 0 ? (
        <Vacio>No hay pagos pendientes.</Vacio>
      ) : (
        <Lista>
          {filas.map((p) => (
            <FilaPago
              key={p.id}
              p={p}
              onResuelto={(id, r) =>
                setResueltos((prev) => {
                  const next = new Set(prev)
                  if (r) next.add(id)
                  else next.delete(id)
                  return next
                })
              }
            />
          ))}
        </Lista>
      )}
    </Marco>
  )
}

function VistaAsunto({ id }: { id: number }) {
  const hoy = hoyIso()
  const story = useAsync(() => fetchAsuntoStory(id), [id])
  if (story.error) return <ErrorCarga mensaje={story.error} reintentar={story.reload} />
  if (!story.data) return <Cargando filas={2} />
  const vivos = story.data.subasuntos.filter((s) => s.status !== "cerrado")
  const [nodo] = arbolDeAsuntos([{ ...story.data.asunto, parentId: null }, ...vivos])
  return (
    <Marco titulo="Asunto">
      <Lista>{nodo ? <NodoFila n={nodo} hoy={hoy} /> : null}</Lista>
    </Marco>
  )
}

export function VistaChat({ v }: { v: VistaAsistente }) {
  switch (v.tipo) {
    case "agenda":
      return <VistaAgenda desde={v.desde} hasta={v.hasta} />
    case "tareas":
      return <VistaTareas v={v} />
    case "movimientos":
      return <VistaMovimientos v={v} />
    case "pagos_pendientes":
      return <VistaPagos />
    case "asunto":
      return <VistaAsunto id={v.id} />
    default:
      return null
  }
}

/** El texto del asistente con lo poco de formato que usa: listas con guion y **negritas**. */
export function TextoAsistente({ texto }: { texto: string }) {
  const bloques: ReactNode[] = []
  let lista: string[] = []
  const negritas = (s: string) =>
    s.split(/(\*\*[^*]+\*\*)/g).map((p, i) =>
      p.startsWith("**") && p.endsWith("**") ? (
        <strong key={i} className="font-extrabold">
          {p.slice(2, -2)}
        </strong>
      ) : (
        p
      ),
    )
  const cerrarLista = () => {
    if (lista.length === 0) return
    bloques.push(
      <ul key={`l${bloques.length}`} className="list-disc space-y-1 pl-5">
        {lista.map((li, i) => (
          <li key={i}>{negritas(li)}</li>
        ))}
      </ul>,
    )
    lista = []
  }
  for (const linea of texto.split("\n")) {
    const m = /^\s*(?:[-•*]|\d+[.)])\s+(.*)$/.exec(linea)
    if (m) {
      lista.push(m[1])
      continue
    }
    cerrarLista()
    if (linea.trim()) bloques.push(<p key={`p${bloques.length}`}>{negritas(linea)}</p>)
  }
  cerrarLista()
  return <div className="space-y-2 text-[16px] leading-snug">{bloques}</div>
}
