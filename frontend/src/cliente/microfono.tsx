// Micrófono siempre a mano: en cualquier pantalla de la app se aprieta, se habla («mete la estadía
// dentro de la beca», «borra este», «junta estos dos») y se aprieta otra vez. La nota va al mismo
// asistente del chat junto con LO QUE ESTÁS VIENDO (`pantalla.ts`), así entiende «este» y «estos».
// La respuesta sale en una hoja con Confirmar / Cancelar cuando propone cambios, y la conversación
// queda también en «Asistente».
import { Fragment, useEffect, useRef, useState } from "react"
import { useLocation } from "react-router-dom"
import { Mic, Square, X } from "lucide-react"
import { toast } from "sonner"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { cn } from "@/lib/utils"
import { aBurbujas, agregarAConversacion, conLimite, nuevoId, puedeGrabar, type Burbuja } from "./conversacion"
import { accionAsistente, enviarAlAsistente, type MensajeAsistente } from "./datos"
import { TextoAsistente, VistaChat } from "./vistas"

export function Microfono({ contexto, onCambio }: { contexto: string; onCambio: () => void }) {
  const { pathname } = useLocation()
  const [grabando, setGrabando] = useState<{ desde: number } | null>(null)
  const [seg, setSeg] = useState(0)
  const [abierto, setAbierto] = useState(false)
  const [pensando, setPensando] = useState(false)
  const [burbujas, setBurbujas] = useState<Burbuja[]>([])
  const grabador = useRef<MediaRecorder | null>(null)
  const trozos = useRef<Blob[]>([])
  const cancelado = useRef(false)
  const inicio = useRef(0)
  // El contexto se lee al SOLTAR, no al apretar: lo que vale es lo que había en pantalla al hablar.
  const contextoActual = useRef(contexto)
  useEffect(() => {
    contextoActual.current = contexto
  }, [contexto])

  useEffect(() => {
    if (!grabando) return
    const id = window.setInterval(() => setSeg(Math.floor((Date.now() - grabando.desde) / 1000)), 500)
    return () => window.clearInterval(id)
  }, [grabando])

  // El chat tiene su propio micrófono.
  if (pathname.startsWith("/app/chat")) return null

  async function turno(yo: Burbuja, llamada: () => Promise<MensajeAsistente[]>) {
    setBurbujas((b) => [...b, yo])
    setPensando(true)
    try {
      const nuevas = aBurbujas(await conLimite(llamada()))
      setBurbujas((b) => [...b, ...nuevas])
      agregarAConversacion([yo, ...nuevas])
      onCambio()
    } catch (e) {
      const err: Burbuja = {
        id: nuevoId(),
        de: "memex",
        texto: `No pude responder: ${e instanceof Error ? e.message : String(e)}`,
        error: true,
      }
      setBurbujas((b) => [...b, err])
    } finally {
      setPensando(false)
    }
  }

  async function empezar() {
    if (!puedeGrabar()) {
      toast.error("Este navegador no deja grabar audio aquí. En la app del celular sí se puede.")
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const rec = new MediaRecorder(stream, { audioBitsPerSecond: 24_000 })
      trozos.current = []
      cancelado.current = false
      rec.ondataavailable = (ev) => ev.data.size > 0 && trozos.current.push(ev.data)
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        const seg = Math.round((Date.now() - inicio.current) / 1000)
        const blob = new Blob(trozos.current, { type: rec.mimeType || "audio/webm" })
        setGrabando(null)
        if (cancelado.current || blob.size === 0) return
        setBurbujas([])
        setAbierto(true)
        const ctx = contextoActual.current
        void turno({ id: nuevoId(), de: "yo", texto: "Nota de voz", audioSeg: seg }, () =>
          enviarAlAsistente("", blob, ctx),
        )
      }
      grabador.current = rec
      inicio.current = Date.now()
      rec.start()
      setSeg(0)
      setGrabando({ desde: inicio.current })
    } catch {
      toast.error("No se pudo usar el micrófono. Revisa el permiso de la app.")
    }
  }

  function terminar(cancelar = false) {
    cancelado.current = cancelar
    grabador.current?.stop()
  }

  function apretar(b: Burbuja, accion: string, etiqueta: string) {
    if (pensando) return
    setBurbujas((xs) => xs.map((x) => (x.id === b.id ? { ...x, usado: true } : x)))
    void turno({ id: nuevoId(), de: "yo", texto: etiqueta.replace(/^\W+\s*/, "") }, () => accionAsistente(accion))
  }

  const lugar = "fixed right-4 bottom-[calc(84px+env(safe-area-inset-bottom))] z-30 md:right-6 md:bottom-6"

  return (
    <>
      {grabando ? (
        <div className={cn(lugar, "c-caja flex h-14 items-center gap-2 bg-c-coral pr-1.5 pl-4 text-c-sobre")}>
          <span className="size-3 animate-pulse rounded-full bg-c-sobre motion-reduce:animate-none" aria-hidden />
          <span className="c-cond w-12 text-[20px] font-extrabold" aria-live="off">
            {Math.floor(seg / 60)}:{String(seg % 60).padStart(2, "0")}
          </span>
          <button
            type="button"
            aria-label="Cancelar la grabación"
            onClick={() => terminar(true)}
            className="inline-flex size-10 items-center justify-center rounded-[6px] border-2 border-c-borde bg-c-sup text-c-tinta"
          >
            <X className="size-5" />
          </button>
          <button
            type="button"
            aria-label="Terminar y enviar"
            onClick={() => terminar()}
            className="inline-flex size-10 items-center justify-center rounded-[6px] border-2 border-c-borde bg-c-tinta text-c-sup"
          >
            <Square className="size-4" fill="currentColor" />
          </button>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => void empezar()}
          disabled={pensando}
          aria-label="Hablarle al asistente sobre lo que estás viendo"
          title="Hablarle al asistente"
          className={cn(
            lugar,
            "c-boton flex size-14 items-center justify-center bg-c-azul text-c-sobre disabled:opacity-60",
          )}
        >
          <Mic className="size-6" strokeWidth={2.5} />
        </button>
      )}

      <Sheet open={abierto} onOpenChange={(o) => (o ? null : setAbierto(false))}>
        <SheetContent
          side="bottom"
          className="cliente mx-auto max-h-[80svh] max-w-lg overflow-y-auto rounded-t-[10px] border-[2.5px] border-c-borde bg-c-sup pb-[max(1rem,env(safe-area-inset-bottom))]"
        >
          <SheetHeader className="pb-0">
            <SheetTitle className="text-[22px] font-black tracking-tight">Asistente</SheetTitle>
            <SheetDescription className="sr-only">Respuesta a tu nota de voz</SheetDescription>
          </SheetHeader>
          <div className="space-y-3 px-4" aria-live="polite">
            {burbujas
              .filter((b) => b.de === "memex" || b.audioSeg == null)
              .map((b) => (
                <Fragment key={b.id}>
                  <div
                    className={cn(
                      "space-y-2.5 rounded-[6px] border-[2.5px] border-c-borde px-3.5 py-2.5 shadow-[3px_3px_0_var(--c-sombra)]",
                      b.de === "yo"
                        ? "ml-8 bg-c-amarillo text-c-sobre"
                        : b.error
                          ? "bg-c-coral text-c-sobre"
                          : "bg-c-sup",
                    )}
                  >
                    {b.de === "memex" ? (
                      <TextoAsistente texto={b.texto} />
                    ) : (
                      <p className="text-[16px] leading-snug whitespace-pre-line">{b.texto}</p>
                    )}
                    {b.botones && b.botones.length > 0 && !b.usado ? (
                      <div className="flex flex-wrap gap-2">
                        {b.botones.map((bt) => (
                          <button
                            key={bt.accion}
                            type="button"
                            disabled={pensando}
                            onClick={() => apretar(b, bt.accion, bt.etiqueta)}
                            className={cn(
                              "c-boton h-10 px-3 text-[15px] font-extrabold disabled:opacity-50",
                              /confirm/.test(bt.accion) ? "bg-c-azul text-c-sobre" : "bg-c-sup",
                            )}
                          >
                            {bt.etiqueta.replace(/^\W+\s*/, "")}
                          </button>
                        ))}
                      </div>
                    ) : null}
                  </div>
                  {b.vistas?.map((v, i) => (
                    <VistaChat key={i} v={v} />
                  ))}
                </Fragment>
              ))}
            {pensando ? (
              <p className="rounded-[6px] border-[2.5px] border-dashed border-c-borde px-3.5 py-2.5 text-[15px] font-bold text-c-tenue">
                {burbujas.some((b) => b.de === "memex") ? "Haciéndolo…" : "Escuchando y pensando…"}
              </p>
            ) : null}
          </div>
        </SheetContent>
      </Sheet>
    </>
  )
}
