// Preparativos en la app de uso diario: lo que hay que hacer ANTES (cargar la tablet la noche antes
// de la clase, los dos documentos para el examen). Son tareas que pertenecen al evento y viven DENTRO
// de él como un desplegable: cerrado, un campo que insiste si falta algo («Por preparar: 2, esta
// noche 21:00»); abierto, la lista con su casilla (marcar completa la tarea). Agregar se hace desde
// el asistente («recuérdame llevar…»). Solo las reglas siguen siendo de vista previa.
import { useState } from "react"
import { Check, ChevronDown, ClipboardList, Globe, Mail, PenLine, Repeat, X } from "lucide-react"
import { marcarPreparativo } from "@/data/preparativos"
import { ORIGEN_LABEL, type Origen, type Preparativo } from "@/lib/preparativos"
import { cn } from "@/lib/utils"
import { hoyIso, nombreDia } from "./dias"
import { VerOrigen } from "./origen"

const ICONO_ORIGEN: Record<Origen, typeof Mail> = {
  manual: PenLine,
  regla: Repeat,
  correo: Mail,
  investigado: Globe,
}

function cuando(p: Preparativo, hoy: string): string {
  const dia = p.avisarEn.slice(0, 10)
  const hora = p.avisarEn.slice(11, 16)
  const d = dia === hoy ? "Hoy" : nombreDia(dia, hoy)
  return `${d.split(" de ")[0]} ${hora}`
}

function para(p: Preparativo, hoy: string): string {
  const d = p.para.dia === hoy ? "hoy" : nombreDia(p.para.dia, hoy).toLowerCase().split(" de ")[0]
  return `${p.para.titulo}, ${d}${p.para.hora ? ` ${p.para.hora}` : ""}`
}

export function OrigenChip({ origen }: { origen: Origen }) {
  const Icono = ICONO_ORIGEN[origen]
  return (
    <span className="inline-flex h-7 items-center gap-1 rounded-full border-2 border-c-borde bg-c-sup px-2.5 text-[13px] font-bold">
      <Icono className="size-3.5" aria-hidden />
      {ORIGEN_LABEL[origen]}
    </span>
  )
}

/** Un preparativo: casilla para marcarlo listo, cuándo avisa, para qué es y de dónde salió. */
export function FilaPreparativo({ p, conPara = true }: { p: Preparativo; conPara?: boolean }) {
  const hoy = hoyIso()
  const listo = p.estado === "listo"
  return (
    <div className={cn("flex items-start gap-3.5 px-4 py-3.5", listo && "bg-c-verde/25")}>
      <button
        type="button"
        role="checkbox"
        aria-checked={listo}
        aria-label={`${listo ? "Desmarcar" : "Marcar listo"}: ${p.texto}`}
        onClick={() => marcarPreparativo(p.id, listo ? "pendiente" : "listo")}
        className={cn(
          "c-boton mt-0.5 flex size-7 shrink-0 items-center justify-center",
          listo ? "bg-c-verde text-c-sobre" : "bg-c-sup hover:bg-c-verde/40",
        )}
      >
        {listo ? <Check className="size-4" strokeWidth={3.5} /> : null}
      </button>
      <div className="min-w-0 flex-1 space-y-2">
        <p className={cn("text-[17px] leading-snug font-semibold", listo && "line-through decoration-2")}>{p.texto}</p>
        <div className="flex flex-wrap items-center gap-2">
          <span className="c-cond inline-flex h-7 items-center rounded-full border-2 border-c-borde bg-c-amarillo px-2.5 text-[14px] font-extrabold text-c-sobre">
            {cuando(p, hoy)}
          </span>
          <OrigenChip origen={p.origen} />
          {p.fuenteInboxIds && p.fuenteInboxIds.length > 0 ? <VerOrigen ids={p.fuenteInboxIds} /> : null}
          {p.fuenteUrl ? (
            <a
              href={p.fuenteUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-7 items-center gap-1 rounded-full border-2 border-c-borde bg-c-sup px-2.5 text-[13px] font-bold"
            >
              <Globe className="size-3.5" aria-hidden />
              Ver fuente
            </a>
          ) : null}
        </div>
        {conPara ? <p className="text-[14px] font-medium text-c-tenue">Para {para(p, hoy)}</p> : null}
      </div>
      {!listo ? (
        <button
          type="button"
          aria-label={`No aplica: ${p.texto}`}
          title="No aplica"
          onClick={() => marcarPreparativo(p.id, "descartado")}
          className="inline-flex size-9 shrink-0 items-center justify-center rounded-[6px] border-2 border-transparent text-c-tenue hover:border-c-borde"
        >
          <X className="size-4" />
        </button>
      ) : null}
    </div>
  )
}

export interface ParaQue {
  tipo: "evento"
  id: number
  titulo: string
  dia: string
  hora: string | null
}

function proximoAviso(
  pendientes: Preparativo[],
  ahora: string,
): { texto: string; atrasado: boolean; hoy: boolean } | null {
  if (pendientes.length === 0) return null
  const p = [...pendientes].sort((a, b) => (a.avisarEn < b.avisarEn ? -1 : 1))[0]
  const hoy = ahora.slice(0, 10)
  const dia = p.avisarEn.slice(0, 10)
  const hora = p.avisarEn.slice(11, 16)
  const atrasado = p.avisarEn.slice(0, 16) <= ahora.slice(0, 16)
  const cuandoTxt =
    dia === hoy
      ? Number(hora.slice(0, 2)) >= 17
        ? `esta noche ${hora}`
        : `hoy ${hora}`
      : nombreDia(dia, hoy).toLowerCase().split(" de ")[0] + ` ${hora}`
  return { texto: atrasado ? `desde ${cuandoTxt}` : cuandoTxt, atrasado, hoy: dia === hoy }
}

function ahoraIso(): string {
  const f = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Bogota",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date())
  const g = (t: string) => f.find((x) => x.type === t)?.value ?? "00"
  return `${g("year")}-${g("month")}-${g("day")}T${g("hour")}:${g("minute")}`
}

/** Los preparativos de UN evento o tarea, dentro de su fila. Cerrado: si falta algo, un campo que
 * insiste (coral si el aviso ya pasó, amarillo si es hoy) con cuántos faltan y el próximo aviso; si
 * todo está listo, verde; si no hay ninguno, apenas «+ Preparativo». Abierto: la lista y agregar. */
export function PreparativosDesplegable({
  items,
  abiertoInicial = false,
}: {
  items: Preparativo[]
  para?: ParaQue
  /** En el resumen del evento la lista ya viene abierta. */
  abiertoInicial?: boolean
}) {
  const vivos = items.filter((p) => p.estado !== "descartado")
  const pendientes = vivos.filter((p) => p.estado === "pendiente")
  const [abierto, setAbierto] = useState(abiertoInicial)
  const prox = proximoAviso(pendientes, ahoraIso())

  if (vivos.length === 0) return null
  let disparador
  {
    const fondo =
      pendientes.length === 0 ? "bg-c-verde" : prox?.atrasado ? "bg-c-coral" : prox?.hoy ? "bg-c-amarillo" : "bg-c-sup"
    disparador = (
      <button
        type="button"
        aria-expanded={abierto}
        onClick={() => setAbierto((v) => !v)}
        className={cn(
          "c-boton flex w-full items-center gap-2 px-3 py-2 text-left",
          fondo,
          fondo === "bg-c-sup" ? "text-c-tinta" : "text-c-sobre",
        )}
      >
        <ClipboardList className="size-5 shrink-0" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block text-[15px] font-extrabold">
            {pendientes.length === 0
              ? `Todo preparado (${vivos.length})`
              : `Por preparar: ${pendientes.length}${vivos.length > pendientes.length ? ` de ${vivos.length}` : ""}`}
          </span>
          {prox ? (
            <span className="block text-[13px] font-bold">
              {prox.atrasado ? "Pendiente " : "Aviso "}
              {prox.texto}
            </span>
          ) : null}
        </span>
        <ChevronDown className={cn("size-5 shrink-0 transition-transform", abierto && "rotate-180")} aria-hidden />
      </button>
    )
  }

  return (
    <div className="space-y-2 pt-1">
      {disparador}
      {abierto ? (
        // `data-quieto`: tocar la lista abierta no abre el resumen de la fila que la contiene
        <div
          data-quieto
          className="cursor-default overflow-hidden rounded-[6px] border-[2.5px] border-c-borde bg-c-sup [&>*+*]:border-t-2 [&>*+*]:border-c-borde"
        >
          {vivos.map((p) => (
            <FilaPreparativo key={p.id} p={p} conPara={false} />
          ))}
        </div>
      ) : null}
    </div>
  )
}

/** Los preparativos de un evento como señal en su fila (la lista vive en el resumen): un icono que
 * toma el color de lo que falta (coral si el aviso ya pasó, amarillo si es hoy, verde si todo está
 * listo). No es un botón: la fila entera abre el resumen. */
export function IndicioPreparativos({ items }: { items: Preparativo[] }) {
  const vivos = items.filter((p) => p.estado !== "descartado")
  if (vivos.length === 0) return null
  const pendientes = vivos.filter((p) => p.estado === "pendiente")
  const prox = proximoAviso(pendientes, ahoraIso())
  const fondo =
    pendientes.length === 0 ? "bg-c-verde" : prox?.atrasado ? "bg-c-coral" : prox?.hoy ? "bg-c-amarillo" : null
  const texto =
    pendientes.length === 0
      ? `Todo preparado (${vivos.length})`
      : `Por preparar: ${pendientes.length}${prox ? `, ${prox.atrasado ? "pendiente" : "aviso"} ${prox.texto}` : ""}`
  return (
    <span
      title={texto}
      className={cn(
        "inline-flex size-6 items-center justify-center rounded-full",
        fondo ? `border-2 border-c-borde text-c-sobre ${fondo}` : "",
      )}
    >
      <ClipboardList className={fondo ? "size-3.5" : "size-[18px]"} aria-hidden />
      <span className="sr-only">{texto}</span>
    </span>
  )
}

export function AvisoVistaPrevia() {
  return (
    <p className="c-caja bg-c-lila px-4 py-3 text-[14px] font-semibold text-c-sobre">
      Las reglas («cada clase de inglés: cargar la tablet») todavía se guardan solo en este dispositivo. Lo demás son
      tareas de verdad: marcarlas se ve igual en todos lados.
    </p>
  )
}
