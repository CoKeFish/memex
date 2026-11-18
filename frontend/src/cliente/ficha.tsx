// «Resumen» de un evento o una tarea: lo que hace falta para actuar, a un toque. Arriba va el
// acceso rápido (el enlace de la reunión, la página del evento, la inscripción, el grupo; los
// códigos de reserva para copiar); debajo, dónde es, de qué se trata, el programa y los mensajes de
// donde salió, que se leen ahí mismo. Antes solo estaba «Documentos» y el enlace había que buscarlo
// dentro del mensaje.
import { useMemo, useState, type ReactNode } from "react"
import { Link } from "react-router-dom"
import {
  AtSign,
  CalendarDays,
  Car,
  Check,
  ClipboardList,
  Copy,
  ExternalLink,
  FolderOpen,
  Globe,
  Link2,
  Map as MapIcon,
  MapPin,
  MessageCircle,
  SlidersHorizontal,
  Ticket,
  Tv,
  Video,
} from "lucide-react"
import { toast } from "sonner"
import type { Tarea } from "@/data/tareas"
import { cn } from "@/lib/utils"
import type { ConsolidatedEvent, EnlaceUtil, TipoEnlace } from "@/types/domain"
import { ComoLlegar } from "./como-llegar"
import { ciudadDeZona, hoyIso, horario, nombreDia, plazo, zonaActual } from "./dias"
import { Codigo, Lectura, Tarjeta, VerAdjunto, Volver, type VistaDoc } from "./documentos"
import { detalleEnlace, juntarEnlaces, nombreEnlace, partirEnlaces, separarEnlaces } from "./enlaces"
import { idsDeEvento } from "./eventos"
import type { Preparativo } from "@/lib/preparativos"
import { Hoja } from "./menu"
import { PreparativosDesplegable } from "./preparativos"
import { Programa } from "./programa"
import { destinoDeEvento, enlaceUber } from "./uber"
import { codigosDe, useDocumentos } from "./useDocumentos"

const ICONO: Record<TipoEnlace, typeof Video> = {
  reunion: Video,
  transmision: Tv,
  entrada: Ticket,
  pagina: CalendarDays,
  inscripcion: ClipboardList,
  grupo: MessageCircle,
  otro: Link2,
  sitio: Globe,
  red: AtSign,
}

/** Lo que se ofrece como botón grande: para esto se abre el resumen. */
const PRINCIPAL = new Set<TipoEnlace>(["reunion", "transmision", "entrada", "pagina", "inscripcion"])
const A_LA_VISTA = 5
const SIN_ENLACES: EnlaceUtil[] = []

function Bloque({ titulo, children }: { titulo: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-[15px] font-extrabold">{titulo}</h3>
      {children}
    </section>
  )
}

function Copiar({ texto, etiqueta, className }: { texto: string; etiqueta: string; className?: string }) {
  const [copiado, setCopiado] = useState(false)
  return (
    <button
      type="button"
      aria-label={etiqueta}
      title={etiqueta}
      onClick={() => {
        void navigator.clipboard.writeText(texto).then(
          () => {
            setCopiado(true)
            window.setTimeout(() => setCopiado(false), 1500)
          },
          () => toast.error("No se pudo copiar."),
        )
      }}
      className={cn("inline-flex shrink-0 items-center justify-center", className)}
    >
      {copiado ? <Check className="size-5" aria-hidden /> : <Copy className="size-5" aria-hidden />}
    </button>
  )
}

function EnlacePrincipal({ e }: { e: EnlaceUtil }) {
  const Icono = ICONO[e.tipo] ?? Link2
  return (
    <div className="flex gap-2">
      <a
        href={e.url}
        target="_blank"
        rel="noopener noreferrer"
        className="c-boton flex min-h-14 min-w-0 flex-1 items-center gap-3 bg-c-azul px-4 py-2 text-c-sobre"
      >
        <Icono className="size-6 shrink-0" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block text-[18px] leading-tight font-extrabold">{nombreEnlace(e)}</span>
          <span className="block truncate text-[13px] font-semibold opacity-90">{detalleEnlace(e)}</span>
        </span>
        <ExternalLink className="size-5 shrink-0" aria-hidden />
      </a>
      <Copiar texto={e.url} etiqueta="Copiar el enlace" className="c-boton w-14 bg-c-sup" />
    </div>
  )
}

function FilaEnlace({ e }: { e: EnlaceUtil }) {
  const Icono = ICONO[e.tipo] ?? Link2
  return (
    <div className="flex items-stretch">
      <a
        href={e.url}
        target="_blank"
        rel="noopener noreferrer"
        className="flex min-w-0 flex-1 items-center gap-3 py-3 pr-2 pl-4 hover:bg-c-suave"
      >
        <Icono className="size-5 shrink-0" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block text-[16px] leading-snug font-bold [overflow-wrap:anywhere]">{nombreEnlace(e)}</span>
          <span className="block truncate text-[13px] font-medium text-c-tenue">{detalleEnlace(e)}</span>
        </span>
        <ExternalLink className="size-4 shrink-0 text-c-tenue" aria-hidden />
      </a>
      <Copiar
        texto={e.url}
        etiqueta="Copiar el enlace"
        className="w-12 border-l-2 border-c-borde text-c-tenue hover:bg-c-suave hover:text-c-tinta"
      />
    </div>
  )
}

/** Un texto del mensaje con sus enlaces tocables; largo, se recorta hasta «Ver todo». */
function Texto({ children }: { children: string }) {
  const [todo, setTodo] = useState(false)
  const largo = children.length > 320 || children.split("\n").length > 7
  return (
    <div className="space-y-1.5">
      <p
        className={cn(
          "text-[15px] leading-relaxed font-medium whitespace-pre-wrap [overflow-wrap:anywhere]",
          largo && !todo && "line-clamp-6",
        )}
      >
        {partirEnlaces(children).map((t, i) =>
          t.url ? (
            <a
              key={i}
              href={t.url}
              target="_blank"
              rel="noopener noreferrer"
              className="font-bold underline decoration-2 underline-offset-2"
            >
              {t.texto}
            </a>
          ) : (
            t.texto
          ),
        )}
      </p>
      {largo ? (
        <button
          type="button"
          onClick={() => setTodo((v) => !v)}
          className="text-[14px] font-bold underline decoration-2 underline-offset-4"
        >
          {todo ? "Ver menos" : "Ver todo"}
        </button>
      ) : null}
    </div>
  )
}

const chip = "inline-flex h-9 items-center gap-1.5 rounded-full border-2 border-c-borde px-3 text-[14px] font-bold"

/** Lo común a cualquier resumen: arriba los enlaces importantes (entrar, inscribirse, la página)
 * y los códigos; los demás enlaces van aparte, más abajo, para no ofrecerlos revueltos; al final
 * los mensajes, y la lectura de un mensaje o un adjunto ocupando la hoja. `propios` = los enlaces
 * que la cosa ya trae consigo. */
function Cuerpo({
  ids,
  titulo,
  propios,
  arriba,
  medio,
  origenTexto,
  opciones,
  onOpciones,
}: {
  ids: number[]
  titulo: string
  propios: EnlaceUtil[]
  arriba?: ReactNode
  medio?: ReactNode
  origenTexto?: string
  opciones: string
  onOpciones: () => void
}) {
  const { docs, error } = useDocumentos(ids, titulo)
  const [vista, setVista] = useState<VistaDoc>({ tipo: "lista" })
  const [todos, setTodos] = useState(false)
  const enlaces = useMemo(() => juntarEnlaces(propios, docs ?? []), [propios, docs])
  const { importantes, otros } = useMemo(() => separarEnlaces(enlaces), [enlaces])
  const codigos = useMemo(() => codigosDe(docs), [docs])

  if (vista.tipo === "leer")
    return (
      <div className="space-y-4 px-4">
        <Volver onClick={() => setVista({ tipo: "lista" })} />
        <Lectura id={vista.id} />
      </div>
    )
  if (vista.tipo === "adjunto")
    return (
      <div className="space-y-4 px-4">
        <Volver onClick={() => setVista({ tipo: "lista" })} />
        <VerAdjunto a={vista.a} />
      </div>
    )

  const buscando = ids.length > 0 && !docs && !error
  const principal = importantes.length > 0 && PRINCIPAL.has(importantes[0].tipo) ? importantes[0] : null
  const masImportantes = principal ? importantes.slice(1) : importantes
  const otrosVisibles = todos ? otros : otros.slice(0, A_LA_VISTA)
  const hayAcceso = enlaces.length > 0 || codigos.length > 0
  // Los que no son para actuar sobre la cosa misma (una grabación, crear una cuenta, la web) van
  // en su propio bloque. Si no hay importantes, son lo único que hay y suben arriba.
  const otrosEnlaces =
    otros.length > 0 ? (
      <Bloque titulo={importantes.length > 0 ? "Otros enlaces" : "Enlaces"}>
        <div className="c-caja divide-y-2 divide-c-borde overflow-hidden bg-c-sup">
          {otrosVisibles.map((e) => (
            <FilaEnlace key={e.clave} e={e} />
          ))}
        </div>
        {otros.length > otrosVisibles.length ? (
          <button
            type="button"
            onClick={() => setTodos(true)}
            className="text-[14px] font-bold underline decoration-2 underline-offset-4"
          >
            Ver {otros.length - otrosVisibles.length} enlaces más
          </button>
        ) : null}
      </Bloque>
    ) : null

  return (
    <div className="space-y-5 px-4">
      {arriba}

      {importantes.length > 0 || codigos.length > 0 || buscando ? (
        <section className="space-y-2.5" aria-label="Acceso rápido">
          {principal ? <EnlacePrincipal e={principal} /> : null}
          {masImportantes.length > 0 ? (
            <div className="c-caja divide-y-2 divide-c-borde overflow-hidden bg-c-sup">
              {masImportantes.map((e) => (
                <FilaEnlace key={e.clave} e={e} />
              ))}
            </div>
          ) : null}
          {codigos.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {codigos.map((c) => (
                <Codigo key={c.valor} c={c} />
              ))}
            </div>
          ) : null}
          {buscando ? (
            <p className="text-[14px] font-semibold text-c-tenue">Buscando enlaces en los mensajes…</p>
          ) : null}
        </section>
      ) : null}
      {importantes.length === 0 ? otrosEnlaces : null}

      {medio}

      {importantes.length > 0 ? otrosEnlaces : null}

      {error ? <p className="text-[15px] font-bold text-c-coral">No se pudieron cargar los mensajes: {error}</p> : null}
      {docs && docs.length > 0 ? (
        <Bloque titulo={docs.length === 1 ? "El mensaje de donde salió" : `Los ${docs.length} mensajes de donde salió`}>
          {!hayAcceso ? (
            <p className="text-[14px] font-medium text-c-tenue">
              No encontré un enlace directo. Si lo hay, está dentro del mensaje.
            </p>
          ) : null}
          <div className="c-caja divide-y-2 divide-c-borde overflow-hidden bg-c-sup">
            {docs.map((d) => (
              <Tarjeta
                key={d.id}
                d={d}
                onLeer={() => setVista({ tipo: "leer", id: d.id })}
                onAdjunto={(a) => setVista({ tipo: "adjunto", a })}
              />
            ))}
          </div>
        </Bloque>
      ) : null}
      {origenTexto ? <p className="text-[14px] leading-snug font-medium text-c-tenue">{origenTexto}</p> : null}

      <button
        type="button"
        onClick={onOpciones}
        className="c-boton inline-flex h-11 w-full items-center justify-center gap-2 bg-c-sup text-[15px] font-extrabold"
      >
        <SlidersHorizontal className="size-4" aria-hidden />
        {opciones}
      </button>
    </div>
  )
}

// ---- Evento -------------------------------------------------------------------------------------

/** «Hoy, 15:30–16:30» / «Jueves 22 de octubre, todo el día», con la repetición si la tiene. */
function cuandoEvento(e: ConsolidatedEvent): string {
  const hoy = hoyIso()
  const dia = e.occursOn ?? e.startsOn
  const h = horario(e)
  let s = `${nombreDia(dia, hoy)}, ${h ?? "todo el día"}`
  if (e.endsOn && e.endsOn > e.startsOn && !e.occursOn) s += ` (hasta ${nombreDia(e.endsOn, hoy).toLowerCase()})`
  if (e.recurrenceHuman) s += `. Se repite: ${e.recurrenceHuman.toLowerCase()}`
  return s
}

const VIRTUAL = /\b(?:meet|zoom|teams|webex|online|virtual|remot[oa]|webinar|en l[ií]nea|videollamada)\b/i

/** El lugar escrito es un sitio al que se va, no un enlace ni «Google Meet». */
function esSitioFisico(e: ConsolidatedEvent): boolean {
  if (e.placeName) return true
  const l = e.location.trim()
  return !!l && !/^(?:https?:\/\/)?[\w.-]+\.[a-z]{2,}\/\S*$/i.test(l) && !VIRTUAL.test(l)
}

function Donde({ e }: { e: ConsolidatedEvent }) {
  const lugar = e.placeName || e.location.trim()
  if (!lugar || !esSitioFisico(e)) return null
  const dia = e.occursOn ?? e.startsOn
  const destino = destinoDeEvento(e)
  return (
    <Bloque titulo="Dónde">
      <div className="space-y-0.5">
        <p className="flex items-start gap-1.5 text-[16px] leading-snug font-bold">
          <MapPin className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span className="[overflow-wrap:anywhere]">{lugar}</span>
        </p>
        {e.placeAddress && e.placeAddress !== lugar ? (
          <p className="pl-[22px] text-[14px] font-medium text-c-tenue">{e.placeAddress}</p>
        ) : null}
      </div>
      {destino ? (
        <div className="flex flex-wrap gap-2">
          <a
            href={`https://www.google.com/maps/search/?api=1&query=${destino.lat},${destino.lng}`}
            target="_blank"
            rel="noopener noreferrer"
            className={cn(chip, "bg-c-sup")}
          >
            <MapIcon className="size-4" aria-hidden />
            Ver en el mapa
          </a>
          <a
            href={enlaceUber(destino)}
            target="_blank"
            rel="noreferrer"
            className={cn(chip, "bg-c-tinta text-c-sup")}
          >
            <Car className="size-4" aria-hidden />
            Pedir Uber
          </a>
          <ComoLlegar e={e} dia={dia} />
        </div>
      ) : null}
    </Bloque>
  )
}

function ContenidoEvento({
  e,
  preparativos,
  onOpciones,
}: {
  e: ConsolidatedEvent
  preparativos: Preparativo[]
  onOpciones: () => void
}) {
  const dia = e.occursOn ?? e.startsOn
  const zona = zonaActual()
  const local = e.horaLocal?.inicio && e.horaLocal.tz !== zona ? e.horaLocal : null
  const estado =
    e.commitment === "anuncio" ? "Convocatoria" : e.commitment === "provisional" ? "Por confirmar" : null
  const programa = (e.itinerario?.length ?? 0) > 0

  return (
    <Cuerpo
      ids={idsDeEvento(e)}
      titulo={e.title}
      propios={e.enlaces ?? SIN_ENLACES}
      origenTexto={e.origenTexto}
      opciones="Cambiar o quitar"
      onOpciones={onOpciones}
      arriba={
        estado || local || e.serieTitulo ? (
          <div className="flex flex-wrap items-center gap-2">
            {e.serieTitulo ? (
              <span className="basis-full text-[14px] font-semibold text-c-tenue [overflow-wrap:anywhere]">
                Sesión de «{e.serieTitulo}»
              </span>
            ) : null}
            {estado ? (
              <span className="inline-flex h-7 items-center rounded-full border-2 border-c-borde bg-c-sup px-2.5 text-[13px] font-bold">
                {estado}
              </span>
            ) : null}
            {local ? (
              <span className="text-[14px] font-semibold text-c-tenue">
                {local.inicio}
                {local.fin ? ` a ${local.fin}` : ""} en hora de {ciudadDeZona(local.tz)}
              </span>
            ) : null}
          </div>
        ) : null
      }
      medio={
        <>
          {/* Lo que hay que alistar va arriba: es lo que tiene plazo. Devuelve nada si no hay. */}
          <PreparativosDesplegable items={preparativos} abiertoInicial />
          <Donde e={e} />
          {e.description.trim() ? (
            // «Detalle» y no «De qué se trata»: es lo que memex anotó al leer el mensaje, y a veces
            // son solo los horarios por país.
            <Bloque titulo="Detalle">
              <Texto>{e.description.trim()}</Texto>
            </Bloque>
          ) : null}
          {programa ? (
            <div className="flex flex-wrap gap-2">
              <Programa e={e} dia={dia} abiertoInicial />
            </div>
          ) : null}
        </>
      }
    />
  )
}

const SIN_PREPARATIVOS: Preparativo[] = []

export function FichaEvento({
  e,
  preparativos = SIN_PREPARATIVOS,
  abierto,
  onCerrar,
  onOpciones,
}: {
  e: ConsolidatedEvent
  /** Lo que hay que alistar para el evento (la lista se marca desde acá). */
  preparativos?: Preparativo[]
  abierto: boolean
  onCerrar: () => void
  /** Abrir el menú de correcciones (horario, nombre, borrar). */
  onOpciones: () => void
}) {
  return (
    <Hoja abierto={abierto} onCerrar={onCerrar} titulo={e.title} subtitulo={cuandoEvento(e)}>
      {abierto ? <ContenidoEvento e={e} preparativos={preparativos} onOpciones={onOpciones} /> : null}
    </Hoja>
  )
}

// ---- Tarea --------------------------------------------------------------------------------------

function enlaceSuelto(url: string): EnlaceUtil {
  const sinEsquema = url.replace(/^https?:\/\//i, "").replace(/\/$/, "")
  return { url, tipo: "otro", etiqueta: "", host: sinEsquema.split("/")[0].replace(/^www\./, ""), clave: sinEsquema }
}

function cuandoTarea(t: Tarea): string | undefined {
  if (!t.dueOn) return undefined
  const p = plazo(t.dueOn, hoyIso()).texto
  return `Para ${p.startsWith("venció") ? `${nombreDia(t.dueOn, hoyIso()).toLowerCase()} (${p})` : p}`
}

function ContenidoTarea({ t, onCerrar, onOpciones }: { t: Tarea; onCerrar: () => void; onOpciones: () => void }) {
  const propios = useMemo(() => t.links.map(enlaceSuelto), [t.links])
  const hoy = hoyIso()
  return (
    <Cuerpo
      ids={t.sourceInboxIds}
      titulo={t.title}
      propios={propios}
      origenTexto={t.origenTexto}
      opciones="Cambiar o cancelar"
      onOpciones={onOpciones}
      arriba={
        t.evento || t.asuntoId != null ? (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[14px] font-semibold">
            {t.evento ? (
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <CalendarDays className="size-4 shrink-0" aria-hidden />
                <span className="[overflow-wrap:anywhere]">
                  Para {t.evento.titulo}
                  {t.evento.dia ? `, ${nombreDia(t.evento.dia, hoy).toLowerCase()}` : ""}
                  {t.evento.hora ? ` ${t.evento.hora}` : ""}
                </span>
              </span>
            ) : null}
            {t.asuntoId != null ? (
              <Link
                to={`/app/asuntos/${t.asuntoId}`}
                onClick={onCerrar}
                className="inline-flex min-w-0 items-center gap-1.5 underline decoration-2 underline-offset-4"
              >
                <FolderOpen className="size-4 shrink-0" aria-hidden />
                <span className="[overflow-wrap:anywhere]">{t.asuntoName ?? "Ir al asunto"}</span>
              </Link>
            ) : null}
          </div>
        ) : null
      }
      medio={
        t.description.trim() ? (
          <Bloque titulo="Qué hay que hacer">
            <Texto>{t.description.trim()}</Texto>
          </Bloque>
        ) : null
      }
    />
  )
}

export function FichaTarea({
  t,
  abierto,
  onCerrar,
  onOpciones,
}: {
  t: Tarea
  abierto: boolean
  onCerrar: () => void
  onOpciones: () => void
}) {
  return (
    <Hoja abierto={abierto} onCerrar={onCerrar} titulo={t.title} subtitulo={cuandoTarea(t)}>
      {abierto ? <ContenidoTarea t={t} onCerrar={onCerrar} onOpciones={onOpciones} /> : null}
    </Hoja>
  )
}
