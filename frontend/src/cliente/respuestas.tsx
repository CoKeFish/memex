// «Por responder»: los mensajes dirigidos a la persona que piden contestar. Cada fila dice quién,
// por dónde le llegó, qué le piden y para cuándo, y trae el borrador listo (copiar, o ya está en
// Gmail/Outlook). «Ya respondí» y «No hace falta» la sacan, con deshacer.
import { useState } from "react"
import { Check, ChevronDown, Copy, Mail, MessageCircle } from "lucide-react"
import { toast } from "sonner"
import { setRespuestaEstado, type Respuesta, type RespuestaVia } from "@/data/respuestas"
import { cn } from "@/lib/utils"
import { hoyIso, plazo } from "./dias"
import { VerOrigen } from "./origen"
import { Pastilla } from "./ui"

const VIA: Record<RespuestaVia, string> = {
  directo: "Para ti",
  copia: "En copia",
  oculta: "Para ti (CCO)",
  grupo: "A todos",
  privado: "Chat",
  respuesta: "Te responden",
  mencion: "Te nombran",
}

/** «Para hoy», «Para el jueves (en 3 días)», «Venció ayer». */
function textoPlazo(texto: string, tono: string): string {
  if (tono === "vencida") return texto.charAt(0).toUpperCase() + texto.slice(1)
  return `Para ${texto}`
}

/** Dónde quedó el borrador listo para enviar, en palabras. */
function dondeQuedo(r: Respuesta): string | null {
  const en = Object.keys(r.borradorEn)
  if (en.includes("gmail")) return "Borrador listo en Gmail"
  if (en.includes("outlook")) return "Borrador listo en Outlook"
  if (r.canal === "correo") return r.fuente === "outlook" ? "Va a quedar en Outlook" : "Va a quedar en Gmail"
  return null
}

export function FilaRespuesta({ r, onQuitada }: { r: Respuesta; onQuitada: (id: number, quitada: boolean) => void }) {
  const [abierto, setAbierto] = useState(false)
  const [ocupado, setOcupado] = useState(false)
  const p = r.plazo ? plazo(r.plazo, hoyIso()) : null
  const quedo = dondeQuedo(r)
  const Icono = r.canal === "correo" ? Mail : MessageCircle

  async function marcar(status: "respondida" | "descartada") {
    setOcupado(true)
    onQuitada(r.id, true)
    try {
      await setRespuestaEstado(r.id, status)
      toast.success(status === "respondida" ? "Marcada como respondida" : "Quitada de la lista", {
        description: r.pide || r.donde,
        action: {
          label: "Deshacer",
          onClick: () => {
            void setRespuestaEstado(r.id, "pendiente").then(() => onQuitada(r.id, false))
          },
        },
      })
    } catch (e) {
      onQuitada(r.id, false)
      toast.error(`No se pudo guardar: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setOcupado(false)
    }
  }

  async function copiar() {
    try {
      await navigator.clipboard.writeText(r.borrador)
      toast.success("Borrador copiado")
    } catch {
      toast.error("No se pudo copiar")
    }
  }

  return (
    <div className="space-y-3 px-4 py-4">
      <div className="min-w-0 space-y-2">
        <p className="flex min-w-0 items-center gap-1.5 text-[14px] font-medium text-c-tenue">
          <Icono className="size-4 shrink-0" aria-hidden />
          <span className="truncate">
            <span className="font-bold text-c-tinta">{r.de || "Alguien"}</span>
            {r.donde ? ` · ${r.donde}` : ""}
          </span>
        </p>
        <p className="text-[17px] leading-snug font-bold">{r.pide || "Te escribieron y espera respuesta"}</p>
        <div className="flex flex-wrap items-center gap-2">
          {p ? <Pastilla tono={p.tono}>{textoPlazo(p.texto, p.tono)}</Pastilla> : null}
          {r.urgencia === "alta" && !p ? <Pastilla tono="hoy">Urgente</Pastilla> : null}
          <span className="text-[14px] font-medium text-c-tenue">{VIA[r.via]}</span>
          <VerOrigen ids={[r.inboxId]} />
        </div>
      </div>

      {r.borrador ? (
        <div className="c-caja overflow-hidden bg-c-sup">
          <button
            type="button"
            aria-expanded={abierto}
            onClick={() => setAbierto((v) => !v)}
            className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left text-[15px] font-bold"
          >
            <span>
              Borrador
              {quedo ? <span className="ml-2 font-medium text-c-tenue">{quedo}</span> : null}
            </span>
            <ChevronDown className={cn("size-5 shrink-0 transition-transform", abierto && "rotate-180")} aria-hidden />
          </button>
          {abierto ? (
            <div className="space-y-3 border-t-2 border-c-borde px-3 py-3">
              {r.asunto ? <p className="text-[14px] font-semibold text-c-tenue">{r.asunto}</p> : null}
              <p className="text-[15px] leading-relaxed whitespace-pre-wrap">{r.borrador}</p>
              {r.faltan.length > 0 ? (
                <p className="text-[14px] font-medium text-c-tenue">Te falta completar: {r.faltan.join(", ")}.</p>
              ) : null}
              <button
                type="button"
                onClick={() => void copiar()}
                className="c-boton inline-flex h-10 items-center gap-2 bg-c-sup px-3 text-[15px] font-bold"
              >
                <Copy className="size-4" aria-hidden />
                Copiar
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="flex gap-3">
        <button
          type="button"
          disabled={ocupado}
          onClick={() => void marcar("respondida")}
          className="c-boton inline-flex h-11 flex-1 items-center justify-center gap-2 bg-c-azul text-[15px] font-extrabold text-c-sobre disabled:opacity-50"
        >
          <Check className="size-4" strokeWidth={3} aria-hidden />
          Ya respondí
        </button>
        <button
          type="button"
          disabled={ocupado}
          onClick={() => void marcar("descartada")}
          className="c-boton h-11 flex-1 bg-c-sup text-[15px] font-bold text-c-tinta disabled:opacity-50"
        >
          No hace falta
        </button>
      </div>
    </div>
  )
}
