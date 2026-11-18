// Piezas visuales del cliente de uso diario, en su mundo: contorno grueso de tinta, sombra dura,
// campos planos de color que significan algo (amarillo = hoy/ahora, coral = atrasado, azul =
// acción, verde = hecho, lila = avisos) y horas en numerales condensados, como una cartelera.
// Nada de ids, métodos ni confianza: eso vive en la consola técnica.
import { useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import {
  ArrowRight,
  CalendarDays,
  Car,
  Check,
  Flag,
  FolderOpen,
  Link2,
  ListOrdered,
  Mail,
  MapPin,
  Navigation,
  Route,
  Tv,
  Video,
} from "lucide-react"
import { toast } from "sonner"
import { cn } from "@/lib/utils"
import { money } from "@/lib/money"
import { CATEGORY_LABEL } from "@/lib/finance"
import { setTareaStatus, type Tarea } from "@/data/tareas"
import { resolvePendingPayment, unresolvePendingPayment, type PendingPayment } from "@/data/finance"
import { expenseOf } from "@/lib/finance-period"
import type { Preparativo } from "@/lib/preparativos"
import type { ConsolidatedEvent, ExpenseCategory, FinanceTransaction } from "@/types/domain"
import { ciudadDeZona, diaCorto, fechaCorta, horario, nombreDia, plazo, zonaActual, type TonoPlazo } from "./dias"
import type { LineaDelDia } from "./linea"
import { esToqueEnFila, useMantener } from "./mantener"
import { BotonMas, MenuEvento, MenuTarea } from "./menu"
import { enlaceParaEntrar } from "./enlaces"
import { idsDeEvento } from "./eventos"
import { FichaEvento, FichaTarea } from "./ficha"
import { VerOrigen } from "./origen"
import { IndicioPreparativos } from "./preparativos"
import { destinoDeEvento, enlaceUber } from "./uber"

// ---- Estructura ---------------------------------------------------------------------------------

export function Seccion({
  titulo,
  cuenta,
  accion,
  children,
  className,
}: {
  titulo: string
  cuenta?: number
  accion?: { texto: string; to: string }
  children: ReactNode
  className?: string
}) {
  return (
    <section className={cn("space-y-3", className)}>
      <div className="flex items-center gap-2.5">
        <h2 className="text-[19px] font-extrabold tracking-tight">{titulo}</h2>
        {cuenta != null && cuenta > 0 ? (
          <span className="c-cond inline-flex h-6 min-w-6 items-center justify-center rounded-full border-2 border-c-borde px-1.5 text-[14px] font-bold">
            {cuenta}
          </span>
        ) : null}
        {accion ? (
          <Link
            to={accion.to}
            className="ml-auto inline-flex items-center gap-1 text-[15px] font-bold underline decoration-2 underline-offset-4 hover:decoration-c-azul"
          >
            {accion.texto}
            <ArrowRight className="size-4" aria-hidden />
          </Link>
        ) : null}
      </div>
      {children}
    </section>
  )
}

/** La caja del mundo con filas separadas por la misma tinta. */
export function Lista({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn("c-caja overflow-hidden bg-c-sup [&>*+*]:border-t-2 [&>*+*]:border-c-borde", className)}>
      {children}
    </div>
  )
}

export function Vacio({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-[6px] border-[2.5px] border-dashed border-c-borde px-5 py-5 text-[15px] font-medium text-c-tenue">
      {children}
    </p>
  )
}

export function Cargando({ filas = 3 }: { filas?: number }) {
  return (
    <Lista>
      {Array.from({ length: filas }, (_, i) => (
        <div key={i} className="flex h-16 items-center gap-4 px-4" aria-hidden>
          <div className="h-4 w-12 animate-pulse rounded-sm bg-c-suave" />
          <div className="h-4 flex-1 animate-pulse rounded-sm bg-c-suave" />
        </div>
      ))}
      <span className="sr-only">Cargando…</span>
    </Lista>
  )
}

export function ErrorCarga({ mensaje, reintentar }: { mensaje: string; reintentar: () => void }) {
  return (
    <div className="c-caja flex items-center justify-between gap-3 bg-c-coral px-4 py-3 text-[15px] font-medium text-c-sobre">
      <span>No se pudo cargar: {mensaje}</span>
      <button type="button" onClick={reintentar} className="c-boton shrink-0 bg-c-sup px-3 py-1 font-bold text-c-tinta">
        Reintentar
      </button>
    </div>
  )
}

const TONO_PASTILLA: Record<TonoPlazo | "neutro", string> = {
  vencida: "bg-c-coral text-c-sobre",
  hoy: "bg-c-amarillo text-c-sobre",
  pronto: "bg-c-sup text-c-tinta",
  luego: "bg-c-sup text-c-tinta",
  neutro: "bg-c-sup text-c-tinta",
}

export function Pastilla({ tono, children }: { tono: TonoPlazo | "neutro"; children: ReactNode }) {
  return (
    <span
      className={cn(
        "inline-flex h-7 items-center rounded-full border-2 border-c-borde px-2.5 text-[13px] font-bold",
        TONO_PASTILLA[tono],
      )}
    >
      {children}
    </span>
  )
}

/** El plazo como pastilla: «Atrasada 3 días», «Hoy», «Mañana», «Jueves (en 3 días)», «20 nov». */
function textoPlazo(texto: string): string {
  if (texto === "venció ayer") return "Atrasada desde ayer"
  if (texto.startsWith("venció hace ")) return `Atrasada ${texto.slice("venció hace ".length)}`
  return texto.charAt(0).toUpperCase() + texto.slice(1)
}

/** Un guion entre letras o cifras («C1-2») no parte la línea: guion que no corta. */
function sinCortes(t: string): string {
  return t.replace(/(\w)-(\w)/g, "$1‑$2")
}

// ---- La cartelera del día ---------------------------------------------------------------------

function Lugar({ e }: { e: ConsolidatedEvent }) {
  const lugar = e.placeName || e.location
  if (!lugar) return null
  return (
    <p className="flex items-center gap-1.5 text-[14px] font-medium text-c-tenue">
      <MapPin className="size-4 shrink-0" aria-hidden />
      <span className="truncate">{lugar}</span>
    </p>
  )
}

/** De dónde salió algo sin mensaje de origen: «Lo pediste al asistente…», «Lo anotaste…». */
export function Origen({ texto }: { texto?: string }) {
  if (!texto) return null
  return <p className="text-[13px] leading-snug font-medium text-c-tenue">{texto}</p>
}

function EstadoEvento({ e }: { e: ConsolidatedEvent }) {
  if (e.commitment === "provisional") return <Pastilla tono="neutro">Por confirmar</Pastilla>
  if (e.commitment === "anuncio") return <Pastilla tono="neutro">Convocatoria</Pastilla>
  return null
}

/** «Pedir Uber» al lugar del evento: abre Uber con el destino puesto (solo con lugar exacto). */
function PedirUber({ e, compacto = false }: { e: ConsolidatedEvent; compacto?: boolean }) {
  const d = destinoDeEvento(e)
  if (!d) return null
  return (
    <a
      href={enlaceUber(d)}
      target="_blank"
      rel="noreferrer"
      aria-label={`Pedir un Uber a ${d.nombre}`}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border-2 border-c-borde bg-c-tinta font-bold text-c-sup",
        compacto ? "h-9 shrink-0 px-3 text-[14px]" : "h-7 px-2.5 text-[13px]",
      )}
    >
      <Car className="size-3.5" aria-hidden />
      Pedir Uber
    </a>
  )
}

const FONDO_SALIDA = {
  ok: "bg-c-amarillo",
  justo: "bg-c-amarillo",
  no_llega: "bg-c-coral",
} as const

/** El día como una cartelera de funciones: la hora en numerales condensados ocupa la columna de la
 * izquierda; la salida es una franja amarilla propia (coral si no alcanza) y «ahora» corta la
 * cartelera con una regla coral. */
/** Un evento de la cartelera: tocarlo abre su resumen (enlaces, lugar, mensajes); el toque largo
 * o «⋯», su menú de correcciones. */
function ConMenu({
  e,
  preparativos,
  children,
  className,
}: {
  e: ConsolidatedEvent
  preparativos?: Preparativo[]
  children: (abrirResumen: () => void) => ReactNode
  className?: string
}) {
  const [menu, setMenu] = useState(false)
  const [resumen, setResumen] = useState(false)
  const mantener = useMantener(() => setMenu(true))
  return (
    <div
      {...mantener}
      // Toda la fila responde (la hora, el lugar, los márgenes), no solo el renglón del nombre.
      onClick={(ev) => {
        if (esToqueEnFila(ev)) setResumen(true)
      }}
      className={cn("relative cursor-pointer select-none hover:bg-c-suave/60", className)}
    >
      {children(() => setResumen(true))}
      <BotonMas
        etiqueta={`Opciones de «${e.title}»`}
        onClick={() => setMenu(true)}
        className="absolute top-2 right-1"
      />
      <FichaEvento
        e={e}
        preparativos={preparativos}
        abierto={resumen}
        onCerrar={() => setResumen(false)}
        onOpciones={() => {
          setResumen(false)
          setMenu(true)
        }}
      />
      <MenuEvento e={e} abierto={menu} onCerrar={() => setMenu(false)} />
    </div>
  )
}

/** El nombre del evento: tocarlo abre el resumen. */
function TituloEvento({ e, onClick }: { e: ConsolidatedEvent; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="block w-full text-left text-[17px] leading-snug font-bold">
      {sinCortes(e.title)}
    </button>
  )
}

/** Un icono que dice qué trae el resumen. No es un botón: la fila entera lo abre. */
function Indicio({ icono: Icono, texto }: { icono: typeof Video; texto: string }) {
  return (
    <span title={texto} className="inline-flex size-6 items-center justify-center">
      <Icono className="size-[18px]" aria-hidden />
      <span className="sr-only">{texto}</span>
    </span>
  )
}

/** Qué trae el resumen de un evento, en iconos: el enlace para entrar, la ruta, el programa, lo que
 * hay que alistar y los mensajes. Los botones de cada cosa viven en el resumen. */
function IndiciosEvento({ e, preparativos }: { e: ConsolidatedEvent; preparativos?: Preparativo[] }) {
  const sala = enlaceParaEntrar(e.enlaces)
  const mensajes = idsDeEvento(e).length
  const ruta = destinoDeEvento(e) != null
  const programa = (e.itinerario?.length ?? 0) > 0
  const enlaces = (e.enlaces?.length ?? 0) > 0
  const alistar = (preparativos ?? []).some((p) => p.estado !== "descartado")
  if (!enlaces && !ruta && !programa && !mensajes && !alistar) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-c-tenue">
      {preparativos ? <IndicioPreparativos items={preparativos} /> : null}
      {sala ? (
        <Indicio
          icono={sala.tipo === "transmision" ? Tv : Video}
          texto={sala.tipo === "transmision" ? "Trae el enlace de la transmisión" : "Trae el enlace para entrar"}
        />
      ) : enlaces ? (
        <Indicio icono={Link2} texto="Trae enlaces" />
      ) : null}
      {ruta ? <Indicio icono={Route} texto="Cómo llegar y pedir Uber" /> : null}
      {programa ? <Indicio icono={ListOrdered} texto="Trae el programa" /> : null}
      {mensajes ? (
        <Indicio icono={Mail} texto={mensajes === 1 ? "El mensaje de donde salió" : `${mensajes} mensajes de donde salió`} />
      ) : null}
    </div>
  )
}

export function LineaDia({
  linea,
  vacio,
  preparativos,
}: {
  linea: LineaDelDia
  vacio: string
  /** Lo que hay que alistar para cada evento: en la fila es un icono; la lista va en el resumen. */
  preparativos?: (e: ConsolidatedEvent) => Preparativo[]
}) {
  const { todoElDia, items } = linea
  const hayAlgo = todoElDia.length > 0 || items.some((it) => it.tipo !== "ahora")
  if (!hayAlgo) return <Vacio>{vacio}</Vacio>
  return (
    <div className="c-caja overflow-hidden bg-c-sup">
      {todoElDia.length > 0 ? (
        <div className="flex border-b-2 border-c-borde">
          <div className="c-cond flex w-[76px] shrink-0 items-start justify-center border-r-2 border-c-borde bg-c-suave px-2 pt-3.5 text-center text-[14px] leading-tight font-extrabold">
            Todo el día
          </div>
          <div className="min-w-0 flex-1 divide-y-2 divide-c-borde">
            {todoElDia.map((e) => (
              <ConMenu
                key={`${e.id}-${e.startsOn}`}
                e={e}
                preparativos={preparativos?.(e)}
                className="space-y-1 py-3 pr-11 pl-4"
              >
                {(abrirResumen) => (
                  <>
                    <TituloEvento e={e} onClick={abrirResumen} />
                    <Lugar e={e} />
                    <EstadoEvento e={e} />
                    <IndiciosEvento e={e} preparativos={preparativos?.(e)} />
                    <Origen texto={e.origenTexto} />
                  </>
                )}
              </ConMenu>
            ))}
          </div>
        </div>
      ) : null}
      <ol className="[&>li+li]:border-t-2 [&>li+li]:border-c-borde">
        {items.map((it) => {
          if (it.tipo === "ahora") {
            return (
              <li key="ahora" className="flex items-center bg-c-coral text-c-sobre" aria-label={`Ahora, ${it.hora}`}>
                <span className="c-cond w-[76px] shrink-0 border-r-2 border-c-borde py-1.5 text-center text-[16px] font-extrabold">
                  {it.hora}
                </span>
                <span className="px-4 text-[14px] font-extrabold">Ahora</span>
              </li>
            )
          }
          if (it.tipo === "salida") {
            return (
              <li
                key={`s-${it.e.id}-${it.hora}`}
                className={cn("flex text-c-sobre", FONDO_SALIDA[it.paso.tono], it.pasado && "opacity-70")}
              >
                <span className="c-cond flex w-[76px] shrink-0 items-center justify-center border-r-2 border-c-borde py-2.5 text-[22px] font-extrabold">
                  {it.paso.hora}
                </span>
                <div className="flex min-w-0 flex-1 items-center gap-2 px-4 py-2.5">
                  <Navigation className="size-4 shrink-0" aria-hidden />
                  <p className="min-w-0 text-[15px] font-bold">
                    {it.paso.accion}
                    {it.paso.como ? <span className="font-medium"> en {it.paso.como}</span> : null}
                    {it.paso.alerta ? <span className="block text-[13px] font-extrabold">{it.paso.alerta}</span> : null}
                  </p>
                  {!it.pasado && it.paso.como.startsWith("carro") ? (
                    <span className="ml-auto">
                      <PedirUber e={it.e} compacto />
                    </span>
                  ) : null}
                </div>
              </li>
            )
          }
          const h = horario(it.e)
          // La hora grande es siempre la del lugar donde está el dueño (la del dispositivo). Si
          // el evento es en otra zona, la hora que dice el mensaje va como dato aparte.
          const zona = zonaActual()
          const lugar = it.e.horaLocal?.inicio && it.e.horaLocal.tz !== zona ? it.e.horaLocal : null
          return (
            <li key={`e-${it.e.id}-${it.hora}`} className={cn(it.pasado && "opacity-70")}>
              {/* La hora va dentro de la fila que responde: tocarla también abre el resumen. */}
              <ConMenu e={it.e} preparativos={preparativos?.(it.e)} className="flex">
                {(abrirResumen) => (
                  <>
                    <span className="c-cond flex w-[76px] shrink-0 flex-col items-center border-r-2 border-c-borde py-3 text-center">
                      <span className="text-[28px] leading-none font-extrabold">{it.hora}</span>
                      {h && h.includes("–") ? (
                        <span className="mt-1 text-[14px] font-semibold text-c-tenue">
                          {it.e.endsOn && it.e.endsOn > it.e.startsOn
                            ? `hasta ${diaCorto(it.e.endsOn)} ${h.split("–")[1]}`
                            : `a ${h.split("–")[1]}`}
                        </span>
                      ) : null}
                    </span>
                    <div className="min-w-0 flex-1 space-y-1 py-3 pr-11 pl-4">
                      <TituloEvento e={it.e} onClick={abrirResumen} />
                      {lugar ? (
                        <p className="text-[13px] font-semibold text-c-tenue">
                          {lugar.inicio}
                          {lugar.fin ? ` a ${lugar.fin}` : ""} en hora de {ciudadDeZona(lugar.tz)}
                          {lugar.end_tz && lugar.end_tz !== lugar.tz
                            ? ` (llega en hora de ${ciudadDeZona(lugar.end_tz)})`
                            : ""}
                        </p>
                      ) : null}
                      <Lugar e={it.e} />
                      <EstadoEvento e={it.e} />
                      <IndiciosEvento e={it.e} preparativos={preparativos?.(it.e)} />
                      <Origen texto={it.e.origenTexto} />
                    </div>
                  </>
                )}
              </ConMenu>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

// ---- Tareas -------------------------------------------------------------------------------------

/** Una tarea con su casilla para completarla. Completar es optimista y se deshace desde el aviso.
 * `onCambio` avisa a la lista para que la quite o la vuelva a poner. */
export function FilaTarea({
  t,
  hoy,
  onCambio,
  conPlazo = true,
  extra,
}: {
  t: Tarea
  hoy: string
  onCambio: (id: number, hecha: boolean) => void
  /** En un grupo que ya dice el plazo («Para hoy») la pastilla sobra. */
  conPlazo?: boolean
  /** Algo más debajo (los preparativos de la tarea). */
  extra?: ReactNode
}) {
  const [hecha, setHecha] = useState(false)
  const [menu, setMenu] = useState(false)
  const [resumen, setResumen] = useState(false)
  const mantener = useMantener(() => setMenu(true))
  const p = t.dueOn ? plazo(t.dueOn, hoy) : null
  const conMeta =
    (conPlazo && p) || t.asuntoName || t.evento || t.priority === "alta" || t.sourceInboxIds.length > 0

  async function completar() {
    setHecha(true)
    try {
      await setTareaStatus(t.id, "completada")
      onCambio(t.id, true)
      toast.success("Tarea hecha", {
        description: t.title,
        action: {
          label: "Deshacer",
          onClick: () => {
            void setTareaStatus(t.id, "pendiente").then(() => {
              setHecha(false)
              onCambio(t.id, false)
            })
          },
        },
      })
    } catch (e) {
      setHecha(false)
      toast.error(`No se pudo marcar: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  return (
    <div
      {...mantener}
      // Toda la fila abre el resumen, salvo la casilla, los botones y lo desplegado.
      onClick={(ev) => {
        if (esToqueEnFila(ev)) setResumen(true)
      }}
      className={cn(
        "flex cursor-pointer items-start gap-3.5 py-3.5 pr-2 pl-4 select-none",
        hecha ? "bg-c-verde/25" : "hover:bg-c-suave/60",
      )}
    >
      <button
        type="button"
        role="checkbox"
        aria-checked={hecha}
        aria-label={`Marcar como hecha: ${t.title}`}
        disabled={hecha}
        onClick={() => void completar()}
        className={cn(
          "c-boton mt-0.5 flex size-7 shrink-0 items-center justify-center",
          hecha ? "bg-c-verde text-c-sobre" : "bg-c-sup hover:bg-c-verde/40",
        )}
      >
        {hecha ? <Check className="size-4" strokeWidth={3.5} /> : null}
      </button>
      <div className="min-w-0 flex-1 space-y-2">
        <button
          type="button"
          onClick={() => setResumen(true)}
          className={cn(
            "block w-full text-left text-[17px] leading-snug font-semibold",
            hecha && "line-through decoration-2",
          )}
        >
          {t.title}
        </button>
        {conMeta ? (
          <div className="flex flex-wrap items-center gap-2">
            {conPlazo && p ? <Pastilla tono={p.tono}>{textoPlazo(p.texto)}</Pastilla> : null}
            {t.priority === "alta" ? (
              <span className="inline-flex h-7 items-center gap-1 rounded-full border-2 border-c-borde bg-c-sup px-2.5 text-[13px] font-extrabold text-c-tinta">
                <Flag className="size-3.5" aria-hidden />
                Importante
              </span>
            ) : null}
            {t.evento ? (
              // Un preparativo: para qué evento es y cuándo es ese evento.
              <span className="inline-flex min-w-0 max-w-full items-center gap-1 text-[14px] font-medium text-c-tenue">
                <CalendarDays className="size-4 shrink-0" aria-hidden />
                <span className="truncate">
                  Para {t.evento.titulo}
                  {t.evento.dia ? `, ${nombreDia(t.evento.dia, hoy).toLowerCase()}` : ""}
                  {t.evento.hora ? ` ${t.evento.hora}` : ""}
                </span>
              </span>
            ) : t.asuntoName ? (
              <span className="inline-flex min-w-0 max-w-full items-center gap-1 text-[14px] font-medium text-c-tenue">
                <FolderOpen className="size-4 shrink-0" aria-hidden />
                <span className="truncate">{t.asuntoName}</span>
              </span>
            ) : null}
            {/* Qué trae el resumen, en iconos: los botones de cada cosa viven allá. */}
            {t.links.length > 0 || t.sourceInboxIds.length > 0 ? (
              <span className="inline-flex items-center gap-1.5 text-c-tenue">
                {t.links.length > 0 ? <Indicio icono={Link2} texto="Trae enlaces" /> : null}
                {t.sourceInboxIds.length > 0 ? (
                  <Indicio
                    icono={Mail}
                    texto={
                      t.sourceInboxIds.length === 1
                        ? "El mensaje de donde salió"
                        : `${t.sourceInboxIds.length} mensajes de donde salió`
                    }
                  />
                ) : null}
              </span>
            ) : null}
          </div>
        ) : null}
        <Origen texto={t.origenTexto} />
        {extra}
      </div>
      <BotonMas etiqueta={`Opciones de «${t.title}»`} onClick={() => setMenu(true)} />
      <FichaTarea
        t={t}
        abierto={resumen}
        onCerrar={() => setResumen(false)}
        onOpciones={() => {
          setResumen(false)
          setMenu(true)
        }}
      />
      <MenuTarea t={t} abierto={menu} onCerrar={() => setMenu(false)} onQuitada={() => onCambio(t.id, true)} />
    </div>
  )
}

// ---- Pagos --------------------------------------------------------------------------------------

/** Un cobro que no se movió (fallido o pendiente): «Ya lo pagué» o «No aplica», con deshacer. */
export function FilaPago({
  p,
  onResuelto,
}: {
  p: PendingPayment
  onResuelto: (id: number, resuelto: boolean) => void
}) {
  const [ocupado, setOcupado] = useState(false)
  const quien = p.product || p.counterparty || CATEGORY_LABEL[p.category as ExpenseCategory] || "Cobro"
  const fallo = p.status === "fallida"
  const cuando = p.ageDays === 0 ? "hoy" : p.ageDays === 1 ? "ayer" : `hace ${p.ageDays} días`

  async function resolver(r: "pagado" | "descartado") {
    setOcupado(true)
    onResuelto(p.id, true)
    try {
      await resolvePendingPayment(p.id, r)
      toast.success(r === "pagado" ? "Marcado como pagado" : "Marcado como no aplica", {
        description: quien,
        action: {
          label: "Deshacer",
          onClick: () => {
            void unresolvePendingPayment(p.id).then(() => onResuelto(p.id, false))
          },
        },
      })
    } catch (e) {
      onResuelto(p.id, false)
      toast.error(`No se pudo guardar: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setOcupado(false)
    }
  }

  return (
    <div className="space-y-3 px-4 py-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 space-y-2">
          <p className="line-clamp-2 text-[17px] leading-snug font-bold">{quien}</p>
          <div className="flex flex-wrap items-center gap-2">
            <Pastilla tono={fallo ? "vencida" : "neutro"}>{fallo ? "El cobro falló" : "Pendiente"}</Pastilla>
            <span className="text-[14px] font-medium text-c-tenue">{cuando}</span>
            <VerOrigen ids={p.sourceInboxIds} />
          </div>
        </div>
        <p className="c-cond shrink-0 text-[24px] leading-none font-extrabold">{money(p.amount, p.currency)}</p>
      </div>
      <div className="flex gap-3">
        <button
          type="button"
          disabled={ocupado}
          onClick={() => void resolver("pagado")}
          className="c-boton h-11 flex-1 bg-c-azul text-[15px] font-extrabold text-c-sobre disabled:opacity-50"
        >
          Ya lo pagué
        </button>
        <button
          type="button"
          disabled={ocupado}
          onClick={() => void resolver("descartado")}
          className="c-boton h-11 flex-1 bg-c-sup text-[15px] font-bold text-c-tinta disabled:opacity-50"
        >
          No aplica
        </button>
      </div>
    </div>
  )
}

// ---- Avisos -------------------------------------------------------------------------------------

export function FilaEnlace({
  to,
  titulo,
  detalle,
  nuevo,
}: {
  to: string
  titulo: string
  detalle?: string
  nuevo?: boolean
}) {
  return (
    <Link to={to} className="flex items-start gap-3 px-4 py-3.5 hover:bg-c-suave">
      <span
        className={cn(
          "mt-1.5 size-3 shrink-0 rounded-full border-2 border-c-borde",
          nuevo ? "bg-c-lila" : "bg-transparent",
        )}
        aria-hidden
      />
      <div className="min-w-0 flex-1 space-y-0.5">
        <p className="text-[16px] leading-snug font-bold">{titulo}</p>
        {detalle ? <p className="line-clamp-2 text-[14px] font-medium text-c-tenue">{detalle}</p> : null}
      </div>
      <ArrowRight className="mt-1 size-4 shrink-0" aria-hidden />
    </Link>
  )
}

/** Un movimiento de plata: qué, cuándo y de qué rubro; lo que entra, en verde. */
export function FilaMovimiento({ t }: { t: FinanceTransaction }) {
  const entra = (t.direction === "ingreso" && t.kind !== "reembolso") || expenseOf(t) < 0
  return (
    <div className="flex items-center gap-3 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="truncate text-[16px] font-bold">{t.product || t.merchant}</p>
        <p className="text-[14px] font-medium text-c-tenue">
          {fechaCorta(t.occurredOn)}, {(CATEGORY_LABEL[t.category as ExpenseCategory] ?? t.category).toLowerCase()}
          {t.kind === "reembolso" ? ", reembolso" : ""}
        </p>
        {t.sourceInboxIds.length > 0 ? (
          <div className="mt-1.5">
            <VerOrigen ids={t.sourceInboxIds} />
          </div>
        ) : null}
      </div>
      <p
        className={cn(
          "c-cond shrink-0 rounded-[4px] px-1.5 text-[18px] font-extrabold",
          entra && "border-2 border-c-borde bg-c-verde text-c-sobre",
        )}
      >
        {entra ? "+" : "\u2212"}
        {money(t.amount, t.currency)}
      </p>
    </div>
  )
}
