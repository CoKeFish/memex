// Menús contextuales del cliente: cada fila (tarea, evento, asunto) se corrige ahí mismo con un
// toque largo o con su botón «⋯», sin ir a la consola. Una hoja abajo con las opciones; cada opción
// que pide un dato (fecha, hora, nombre) abre su paso en la misma hoja, y lo que no se deshace
// (borrar, cancelar) pide confirmar ahí, sin diálogos del navegador.
import { useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import {
  ArrowLeft,
  CalendarClock,
  CalendarMinus,
  CalendarPlus,
  CalendarX,
  Clock,
  Flag,
  FolderInput,
  FolderOpen,
  Merge,
  MoreHorizontal,
  Pencil,
  Trash2,
  X,
} from "lucide-react"
import { toast } from "sonner"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { setTareaStatus, type Tarea } from "@/data/tareas"
import { cn } from "@/lib/utils"
import type { ConsolidatedEvent } from "@/types/domain"
import { fetchEventosEnZona } from "./eventos"
import { useAsync } from "@/lib/use-async"
import { borrarEvento, corregirEvento, corregirTarea, fusionarEventos, ponerEstadoEvento } from "./datos"
import { esMio, eventosDelDia, hoyIso, nombreDia, sumarDias } from "./dias"
import { Selector } from "./organizar"
import { useRecarga } from "./recarga"

const campo =
  "h-12 w-full rounded-[6px] border-[2.5px] border-c-borde bg-c-sup px-3 text-[17px] font-medium outline-none focus-visible:shadow-[3px_3px_0_var(--c-azul)]"

/** El «⋯» visible de cada fila: el toque largo no se descubre solo. */
export function BotonMas({
  etiqueta,
  onClick,
  className,
}: {
  etiqueta: string
  onClick: () => void
  className?: string
}) {
  return (
    <button
      type="button"
      aria-label={etiqueta}
      title={etiqueta}
      onClick={(e) => {
        e.preventDefault()
        e.stopPropagation()
        onClick()
      }}
      className={cn(
        "inline-flex size-9 shrink-0 items-center justify-center rounded-[6px] border-2 border-transparent text-c-tenue hover:border-c-borde hover:text-c-tinta",
        className,
      )}
    >
      <MoreHorizontal className="size-5" />
    </button>
  )
}

export function Hoja({
  abierto,
  onCerrar,
  titulo,
  subtitulo,
  children,
}: {
  abierto: boolean
  onCerrar: () => void
  titulo: string
  subtitulo?: string
  children: ReactNode
}) {
  return (
    <Sheet open={abierto} onOpenChange={(o) => (o ? null : onCerrar())}>
      <SheetContent
        side="bottom"
        className="cliente mx-auto max-h-[92svh] max-w-lg overflow-y-auto rounded-t-[10px] border-[2.5px] border-c-borde bg-c-sup pb-[max(1rem,env(safe-area-inset-bottom))]"
      >
        <SheetHeader className="pb-0">
          <SheetTitle className="pr-8 text-[22px] leading-tight font-black tracking-tight">{titulo}</SheetTitle>
          <SheetDescription className={subtitulo ? "text-[15px] font-medium text-c-tenue" : "sr-only"}>
            {subtitulo ?? titulo}
          </SheetDescription>
        </SheetHeader>
        {children}
      </SheetContent>
    </Sheet>
  )
}

export function Opcion({
  icono,
  children,
  detalle,
  peligro = false,
  onClick,
}: {
  icono: ReactNode
  children: string
  detalle?: string
  peligro?: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn("flex w-full items-center gap-3 px-4 py-3.5 text-left hover:bg-c-suave", peligro && "text-c-coral")}
    >
      <span className="shrink-0 [&>svg]:size-5">{icono}</span>
      <span className="min-w-0 flex-1">
        <span className="block text-[17px] font-bold">{children}</span>
        {detalle ? <span className="block text-[14px] font-medium text-c-tenue">{detalle}</span> : null}
      </span>
    </button>
  )
}

export function Opciones({ children }: { children: ReactNode }) {
  return <div className="c-caja mx-4 divide-y-2 divide-c-borde overflow-hidden bg-c-sup">{children}</div>
}

function Paso({ volver, children }: { volver: () => void; children: ReactNode }) {
  return (
    <div className="space-y-4 px-4">
      <button
        type="button"
        onClick={volver}
        className="inline-flex items-center gap-1.5 text-[15px] font-bold underline decoration-2 underline-offset-4"
      >
        <ArrowLeft className="size-4" aria-hidden />
        Volver
      </button>
      {children}
    </div>
  )
}

function Boton({
  children,
  onClick,
  disabled,
  tono = "azul",
}: {
  children: string
  onClick: () => void
  disabled?: boolean
  tono?: "azul" | "coral" | "neutro"
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "c-boton h-12 w-full text-[17px] font-extrabold disabled:opacity-50",
        tono === "azul" ? "bg-c-azul text-c-sobre" : tono === "coral" ? "bg-c-coral text-c-sobre" : "bg-c-sup",
      )}
    >
      {children}
    </button>
  )
}

function Chip({ activo, onClick, children }: { activo: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={activo}
      className={cn(
        "h-9 rounded-full border-2 border-c-borde px-3 text-[14px] font-bold",
        activo ? "bg-c-amarillo text-c-sobre" : "bg-c-sup hover:bg-c-suave",
      )}
    >
      {children}
    </button>
  )
}

/** Corre una acción del menú: aviso, recarga de las pantallas y cierre de la hoja. */
function useAccion(onCerrar: () => void) {
  const { recargar } = useRecarga()
  const [enviando, setEnviando] = useState(false)
  async function hacer(accion: () => Promise<unknown>, exito: string) {
    setEnviando(true)
    try {
      await accion()
      toast.success(exito)
      recargar()
      onCerrar()
    } catch (e) {
      toast.error(`No se pudo: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setEnviando(false)
    }
  }
  return { enviando, hacer }
}

// ---- Tarea --------------------------------------------------------------------------------------

type PasoTarea = "menu" | "fecha" | "nombre" | "asunto" | "cancelar"

export function MenuTarea({
  t,
  abierto,
  onCerrar,
  onQuitada,
}: {
  t: Tarea
  abierto: boolean
  onCerrar: () => void
  /** La tarea deja la lista (cancelada). */
  onQuitada?: () => void
}) {
  return (
    <Hoja abierto={abierto} onCerrar={onCerrar} titulo="Tarea" subtitulo={t.title}>
      <PasosTarea t={t} onCerrar={onCerrar} onQuitada={onQuitada} />
    </Hoja>
  )
}

function PasosTarea({ t, onCerrar, onQuitada }: { t: Tarea; onCerrar: () => void; onQuitada?: () => void }) {
  const hoy = hoyIso()
  const [paso, setPaso] = useState<PasoTarea>("menu")
  const [fecha, setFecha] = useState(t.dueOn ?? sumarDias(hoy, 1))
  const [nombre, setNombre] = useState(t.title)
  const { enviando, hacer } = useAccion(onCerrar)
  const volver = () => setPaso("menu")
  const conFecha = (d: string | null, aviso: string) => void hacer(() => corregirTarea(t.id, { dueOn: d }), aviso)

  if (paso === "fecha") {
    const atajos = [
      { label: "Hoy", v: hoy },
      { label: "Mañana", v: sumarDias(hoy, 1) },
      { label: "En una semana", v: sumarDias(hoy, 7) },
    ]
    return (
      <Paso volver={volver}>
        <p className="text-[17px] font-extrabold">¿Para cuándo?</p>
        <div className="flex flex-wrap gap-2">
          {atajos.map((a) => (
            <Chip key={a.label} activo={fecha === a.v} onClick={() => setFecha(a.v)}>
              {a.label}
            </Chip>
          ))}
        </div>
        <input
          type="date"
          value={fecha}
          onChange={(e) => setFecha(e.target.value)}
          className={campo}
          aria-label="Fecha"
        />
        <Boton
          disabled={!fecha || enviando}
          onClick={() => conFecha(fecha, `Para ${nombreDia(fecha, hoy).toLowerCase()}`)}
        >
          Guardar fecha
        </Boton>
        {t.dueOn ? (
          <Boton tono="neutro" disabled={enviando} onClick={() => conFecha(null, "Quedó sin fecha")}>
            Quitar la fecha
          </Boton>
        ) : null}
      </Paso>
    )
  }

  if (paso === "nombre") {
    const listo = nombre.trim().length > 0 && nombre.trim() !== t.title && !enviando
    return (
      <Paso volver={volver}>
        <label className="block space-y-1.5">
          <span className="text-[15px] font-bold">Nombre</span>
          <input autoFocus value={nombre} onChange={(e) => setNombre(e.target.value)} className={campo} />
        </label>
        <Boton
          disabled={!listo}
          onClick={() => void hacer(() => corregirTarea(t.id, { title: nombre.trim() }), "Nombre cambiado")}
        >
          Guardar nombre
        </Boton>
      </Paso>
    )
  }

  if (paso === "asunto") {
    return (
      <Paso volver={volver}>
        <p className="text-[17px] font-extrabold">¿De qué asunto es?</p>
        <Selector
          excluir={new Set(t.asuntoId != null ? [t.asuntoId] : [])}
          onElegir={(a) => void hacer(() => corregirTarea(t.id, { asuntoId: a.id }), `Ahora es de «${a.name}»`)}
        />
        {t.asuntoId != null ? (
          <Boton
            tono="neutro"
            disabled={enviando}
            onClick={() => void hacer(() => corregirTarea(t.id, { asuntoId: null }), "Quedó sin asunto")}
          >
            Sacarla del asunto
          </Boton>
        ) : null}
      </Paso>
    )
  }

  if (paso === "cancelar") {
    return (
      <Paso volver={volver}>
        <p className="text-[17px] font-extrabold">¿Cancelar «{t.title}»?</p>
        <p className="text-[15px] leading-snug font-medium">
          Ya no hay que hacerla: sale de la lista. Si ya la hiciste, mejor márcala como hecha.
        </p>
        <Boton
          tono="coral"
          disabled={enviando}
          onClick={() =>
            void hacer(async () => {
              await setTareaStatus(t.id, "cancelada")
              onQuitada?.()
            }, "Tarea cancelada")
          }
        >
          Cancelar la tarea
        </Boton>
      </Paso>
    )
  }

  const manana = sumarDias(hoy, 1)
  return (
    <Opciones>
      {t.dueOn !== manana ? (
        <Opcion icono={<CalendarClock />} onClick={() => conFecha(manana, "Para mañana")}>
          Pasar a mañana
        </Opcion>
      ) : null}
      <Opcion icono={<Clock />} detalle={t.dueOn ? undefined : "Ahora no tiene fecha"} onClick={() => setPaso("fecha")}>
        Cambiar la fecha
      </Opcion>
      <Opcion
        icono={<Flag />}
        onClick={() =>
          void hacer(
            () => corregirTarea(t.id, { priority: t.priority === "alta" ? "normal" : "alta" }),
            t.priority === "alta" ? "Ya no está marcada importante" : "Marcada importante",
          )
        }
      >
        {t.priority === "alta" ? "Quitar «importante»" : "Marcar importante"}
      </Opcion>
      <Opcion icono={<Pencil />} onClick={() => setPaso("nombre")}>
        Cambiar nombre
      </Opcion>
      <Opcion icono={<FolderInput />} detalle={t.asuntoName ?? undefined} onClick={() => setPaso("asunto")}>
        {t.asuntoId != null ? "Cambiar de asunto" : "Ponerla en un asunto"}
      </Opcion>
      {t.asuntoId != null ? (
        <Link
          to={`/app/asuntos/${t.asuntoId}`}
          onClick={onCerrar}
          className="flex items-center gap-3 px-4 py-3.5 hover:bg-c-suave"
        >
          <FolderOpen className="size-5 shrink-0" aria-hidden />
          <span className="text-[17px] font-bold">Ir al asunto</span>
        </Link>
      ) : null}
      <Opcion icono={<X />} peligro onClick={() => setPaso("cancelar")}>
        Cancelar la tarea
      </Opcion>
    </Opciones>
  )
}

// ---- Evento -------------------------------------------------------------------------------------

type PasoEvento = "menu" | "hora" | "nombre" | "borrar" | "mismo"

export function MenuEvento({ e, abierto, onCerrar }: { e: ConsolidatedEvent; abierto: boolean; onCerrar: () => void }) {
  return (
    <Hoja abierto={abierto} onCerrar={onCerrar} titulo="Evento" subtitulo={e.title}>
      <PasosEvento e={e} onCerrar={onCerrar} />
    </Hoja>
  )
}

function PasosEvento({ e, onCerrar }: { e: ConsolidatedEvent; onCerrar: () => void }) {
  const hoy = hoyIso()
  const serie = (e.recurrence?.length ?? 0) > 0
  const dia = e.occursOn ?? e.startsOn
  const [paso, setPaso] = useState<PasoEvento>("menu")
  const [alcance, setAlcance] = useState<"dia" | "serie">("serie")
  const [inicio, setInicio] = useState(e.startTime?.slice(0, 5) ?? "")
  const [fin, setFin] = useState(e.endTime?.slice(0, 5) ?? "")
  // En el día de una sesión el nombre que se ve es el del aviso; lo que se renombra es la serie.
  const [nombre, setNombre] = useState(e.serieTitulo ?? e.title)
  const { enviando, hacer } = useAccion(onCerrar)
  const volver = () => setPaso("menu")
  const soloDia = serie && alcance === "dia" ? dia : undefined
  const cuando = nombreDia(dia, hoy).toLowerCase()
  // «hoy», «mañana», «ayer» o «el miércoles 21 de octubre»
  const elDia = ["hoy", "mañana", "ayer"].includes(cuando) ? cuando : `el ${cuando}`

  const Alcance = serie ? (
    <div className="space-y-1.5">
      <p className="text-[14px] font-bold text-c-tenue">Se repite ({e.recurrenceHuman ?? "serie"}). ¿Qué cambia?</p>
      <div className="flex flex-wrap gap-2">
        <Chip activo={alcance === "serie"} onClick={() => setAlcance("serie")}>
          Toda la serie
        </Chip>
        <Chip activo={alcance === "dia"} onClick={() => setAlcance("dia")}>
          {`Solo ${elDia}`}
        </Chip>
      </div>
    </div>
  ) : null

  if (paso === "hora") {
    const listo = !!inicio && (!fin || fin > inicio) && !enviando
    return (
      <Paso volver={volver}>
        {Alcance}
        <div className="grid grid-cols-2 gap-3">
          <label className="block space-y-1.5">
            <span className="text-[15px] font-bold">Empieza</span>
            <input type="time" value={inicio} onChange={(x) => setInicio(x.target.value)} className={campo} />
          </label>
          <label className="block space-y-1.5">
            <span className="text-[15px] font-bold">Termina</span>
            <input type="time" value={fin} onChange={(x) => setFin(x.target.value)} className={campo} />
          </label>
        </div>
        {fin && inicio && fin <= inicio ? (
          <p className="text-[14px] font-bold text-c-coral">La hora de fin tiene que ser después del inicio.</p>
        ) : null}
        <Boton
          disabled={!listo}
          onClick={() =>
            void hacer(
              () => corregirEvento(e.id, { startTime: inicio, endTime: fin || null, instancia: soloDia }),
              fin ? `Ahora de ${inicio} a ${fin}` : `Ahora a las ${inicio}`,
            )
          }
        >
          Guardar horario
        </Boton>
      </Paso>
    )
  }

  if (paso === "nombre") {
    const listo = nombre.trim().length > 0 && nombre.trim() !== (e.serieTitulo ?? e.title) && !enviando
    return (
      <Paso volver={volver}>
        {Alcance}
        <label className="block space-y-1.5">
          <span className="text-[15px] font-bold">Nombre</span>
          <input autoFocus value={nombre} onChange={(x) => setNombre(x.target.value)} className={campo} />
        </label>
        <Boton
          disabled={!listo}
          onClick={() =>
            void hacer(() => corregirEvento(e.id, { title: nombre.trim(), instancia: soloDia }), "Nombre cambiado")
          }
        >
          Guardar nombre
        </Boton>
      </Paso>
    )
  }

  if (paso === "mismo") {
    return (
      <Paso volver={volver}>
        <p className="text-[17px] font-extrabold">¿Con cuál es el mismo evento?</p>
        <p className="text-[15px] leading-snug font-medium">
          Quedan en uno solo, con los mensajes y documentos de los dos.
        </p>
        <MismoQue
          e={e}
          dia={dia}
          onElegir={(o) => void hacer(() => fusionarEventos(e.id, o.id), `Unido con «${o.title}»`)}
          deshabilitado={enviando}
        />
      </Paso>
    )
  }

  if (paso === "borrar") {
    return (
      <Paso volver={volver}>
        {Alcance}
        <p className="text-[17px] font-extrabold">
          {soloDia ? `¿Quitar «${e.title}» solo ${elDia}?` : `¿Borrar «${e.title}»?`}
        </p>
        <p className="text-[15px] leading-snug font-medium">
          {soloDia
            ? "Solo ese día; la serie sigue."
            : serie
              ? "Se borra la serie entera. No se puede deshacer."
              : "No se puede deshacer."}{" "}
          En tu Google Calendar solo se borra si lo había puesto memex.
        </p>
        <Boton
          tono="coral"
          disabled={enviando}
          onClick={() =>
            void hacer(() => borrarEvento(e.id, { instancia: soloDia }), soloDia ? "Quitado ese día" : "Evento borrado")
          }
        >
          {soloDia ? "Quitar ese día" : "Borrar"}
        </Boton>
      </Paso>
    )
  }

  // Solo lo que memex leyó de un mensaje puede volver a ser convocatoria: lo que anotaste tú o
  // viene de tu calendario ya es tuyo, y para quitarlo está «Borrar».
  const soloDeMensajes = e.origins.length > 0 && e.origins.every((o) => o === "extraction")

  return (
    <Opciones>
      {!esMio(e) ? (
        <Opcion
          icono={<CalendarPlus />}
          detalle="Voy a ir: cuenta como compromiso tuyo"
          onClick={() => void hacer(() => ponerEstadoEvento(e.id, "confirmado"), "Quedó en tu agenda")}
        >
          Poner en mi agenda
        </Opcion>
      ) : soloDeMensajes ? (
        <Opcion
          icono={<CalendarMinus />}
          detalle="No voy: queda como convocatoria"
          onClick={() => void hacer(() => ponerEstadoEvento(e.id, "anuncio"), "Quedó como convocatoria")}
        >
          Sacar de mi agenda
        </Opcion>
      ) : null}
      <Opcion
        icono={<Clock />}
        detalle={e.startTime ? undefined : "Ahora es de todo el día"}
        onClick={() => setPaso("hora")}
      >
        Cambiar el horario
      </Opcion>
      <Opcion icono={<Pencil />} onClick={() => setPaso("nombre")}>
        Cambiar nombre
      </Opcion>
      <Opcion icono={<Merge />} detalle="Si llegó dos veces (dos correos)" onClick={() => setPaso("mismo")}>
        Es el mismo que…
      </Opcion>
      <Opcion icono={serie ? <CalendarX /> : <Trash2 />} peligro onClick={() => setPaso("borrar")}>
        {serie ? "Quitar o borrar" : "Borrar"}
      </Opcion>
    </Opciones>
  )
}

/** Los otros eventos de ese día (y del anterior y el siguiente), para elegir con cuál es el mismo. */
function MismoQue({
  e,
  dia,
  onElegir,
  deshabilitado,
}: {
  e: ConsolidatedEvent
  dia: string
  onElegir: (o: ConsolidatedEvent) => void
  deshabilitado: boolean
}) {
  const hoy = hoyIso()
  const eventos = useAsync(() => fetchEventosEnZona(), [])
  if (eventos.error) return <p className="text-[15px] font-bold text-c-coral">{eventos.error}</p>
  if (!eventos.data) return <p className="text-[15px] font-semibold text-c-tenue">Cargando…</p>
  const candidatos = [sumarDias(dia, -1), dia, sumarDias(dia, 1)]
    .flatMap((d) => eventosDelDia(eventos.data ?? [], d, true, true).map((o) => ({ o, d })))
    .filter(({ o }) => o.id !== e.id)
    .filter(({ o }, i, xs) => xs.findIndex((x) => x.o.id === o.id) === i)
  if (candidatos.length === 0)
    return <p className="text-[15px] font-medium text-c-tenue">No hay otros eventos cerca de ese día.</p>
  return (
    <div className="c-caja max-h-[45svh] divide-y-2 divide-c-borde overflow-y-auto bg-c-sup">
      {candidatos.map(({ o, d }) => (
        <button
          key={o.id}
          type="button"
          disabled={deshabilitado}
          onClick={() => onElegir(o)}
          className="block w-full px-4 py-3 text-left hover:bg-c-suave disabled:opacity-50"
        >
          <span className="block text-[16px] font-bold">{o.title}</span>
          <span className="block text-[13px] font-medium text-c-tenue">
            {nombreDia(d, hoy)}
            {o.startTime ? `, ${o.startTime.slice(0, 5)}` : ""}
          </span>
        </button>
      ))}
    </div>
  )
}
