// «Asistente»: el chat con memex dentro de la app. Es el mismo asistente del bot de Telegram (mismo
// cerebro, mismas confirmaciones): se le escribe, se le manda una nota de voz o fotos, contesta, y
// cuando quiere escribir algo (agendar, registrar, crear una tarea) lo propone con Confirmar /
// Cancelar. La conversación se guarda en el servidor: sigue hasta que se abre otra, se puede volver
// a una anterior, deshacer lo último, repetirlo o detenerlo (los mismos comandos del bot, con «/» o
// desde el menú). En el dispositivo queda solo lo que hay en pantalla.
import { Fragment, useEffect, useRef, useState } from "react"
import {
  History,
  ImagePlus,
  Images,
  Info,
  ListCollapse,
  Mic,
  MoreHorizontal,
  PenLine,
  RotateCcw,
  Send,
  Square,
  SquarePen,
  Undo2,
  X,
} from "lucide-react"
import { toast } from "sonner"
import { useAsync } from "@/lib/use-async"
import { cn } from "@/lib/utils"
import { comandoDe, sugerencias, type Comando } from "../comandos"
import {
  aBurbujas,
  burbujasDeGuardada,
  conLimite,
  guardarConversacion,
  leerConversacion,
  nuevoId,
  puedeGrabar,
  sinUltimoIntercambio,
  type Burbuja,
} from "../conversacion"
import {
  accionAsistente,
  conversacionesAsistente,
  enviarAlAsistente,
  enviarFotosAlAsistente,
  mensajesDeConversacion,
  type ConversacionGuardada,
  type MensajeAsistente,
} from "../datos"
import { MAX_FOTOS, prepararFoto } from "../fotos"
import { Hoja, Opcion, Opciones } from "../menu"
import { useRecarga } from "../recarga"
import { Cargando, ErrorCarga, Vacio } from "../ui"
import { TextoAsistente, VistaChat } from "../vistas"

const SUGERENCIAS = [
  "¿Qué tengo mañana?",
  "Pagué 25.000 de Uber",
  "Recuérdame llevar la cédula a la cita",
  "¿Cuánto llevo gastado este mes?",
]

/** Leer varias fotos toma más que un mensaje de texto. */
const LIMITE_FOTOS_MS = 300_000

interface Adjunto {
  id: string
  blob: Blob
  url: string
}

function cuando(iso: string): string {
  const d = new Date(iso)
  const hoy = new Date()
  const hora = d.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" })
  if (d.toDateString() === hoy.toDateString()) return `hoy ${hora}`
  return `${d.toLocaleDateString("es", { day: "numeric", month: "short" })} ${hora}`
}

export function ChatPage() {
  const { recargar, anotar } = useRecarga()
  const [burbujas, setBurbujas] = useState<Burbuja[]>(leerConversacion)
  const [texto, setTexto] = useState("")
  const [pensando, setPensando] = useState(false)
  const [grabando, setGrabando] = useState<{ desde: number } | null>(null)
  const [adjuntos, setAdjuntos] = useState<Adjunto[]>([])
  const [preparando, setPreparando] = useState(false)
  const [menu, setMenu] = useState(false)
  const [lista, setLista] = useState(false)
  const [, setTick] = useState(0)
  const grabador = useRef<MediaRecorder | null>(null)
  const trozos = useRef<Blob[]>([])
  const cancelado = useRef(false)
  const inicio = useRef(0)
  const fin = useRef<HTMLDivElement>(null)
  const selector = useRef<HTMLInputElement>(null)
  const caja = useRef<HTMLTextAreaElement>(null)
  /** Las fotos de cada burbuja mía, mientras dure la visita (no se guardan en el dispositivo). */
  const miniaturas = useRef(new Map<string, string[]>())

  useEffect(() => {
    guardarConversacion(burbujas)
    fin.current?.scrollIntoView({ block: "end", behavior: "smooth" })
  }, [burbujas, pensando])

  useEffect(() => {
    if (!grabando) return
    const id = window.setInterval(() => setTick((t) => t + 1), 500)
    return () => window.clearInterval(id)
  }, [grabando])

  useEffect(() => {
    const urls = miniaturas.current
    return () => urls.forEach((lote) => lote.forEach((u) => URL.revokeObjectURL(u)))
  }, [])

  /** Un turno: pinta lo mío, espera la respuesta y la pinta con `aplicar` (por defecto, al final). */
  async function turno(
    yo: Burbuja | null,
    llamada: () => Promise<MensajeAsistente[]>,
    opciones: {
      limite?: number
      aplicar?: (previas: Burbuja[], resp: Burbuja[]) => Burbuja[]
      luego?: (resp: Burbuja[]) => void
    } = {},
  ) {
    if (yo) setBurbujas((b) => [...b, yo])
    // Un turno detenido o que falló no quedó en la conversación guardada: se marca aparte para
    // que «deshacer» no lo confunda con el último intercambio de verdad.
    const aparte = (b: Burbuja[]) => (yo ? b.map((x) => (x.id === yo.id ? { ...x, aparte: true } : x)) : b)
    setPensando(true)
    try {
      const resp = aBurbujas(await conLimite(llamada(), opciones.limite))
      const detenido = resp.some((r) => r.texto.startsWith("⏹"))
      setBurbujas((b) => {
        const previas = detenido ? aparte(b) : b
        return opciones.aplicar ? opciones.aplicar(previas, resp) : [...previas, ...resp]
      })
      opciones.luego?.(resp)
      recargar()
    } catch (e) {
      setBurbujas((b) => [
        ...aparte(b),
        {
          id: nuevoId(),
          de: "memex",
          texto: `No pude responder: ${e instanceof Error ? e.message : String(e)}`,
          error: true,
        },
      ])
    } finally {
      setPensando(false)
    }
  }

  /** Pinta en pantalla la conversación en la que quedó el chat (después de retomar una). */
  async function pintarActual(resp: Burbuja[]) {
    try {
      const actual = (await conversacionesAsistente()).find((c) => c.actual)
      if (!actual) return
      const guardadas = burbujasDeGuardada(await mensajesDeConversacion(actual.id))
      setBurbujas([...guardadas, ...resp])
    } catch {
      // se queda con lo que había en pantalla: la conversación igual quedó retomada
    }
  }

  /** Un comando del chat (`/nuevo`, `/deshacer`…): lo atiende el servidor y acá se acomoda la
   * pantalla. `etiqueta` es lo que se muestra como dicho por mí cuando viene de un botón. */
  function comando(linea: string, etiqueta?: string) {
    const nombre = comandoDe(linea)
    if (nombre === "parar") {
      // Mientras piensa: corta el turno en curso (su respuesta llega como «Detenido»).
      void enviarAlAsistente(linea)
        .then((resp) => setBurbujas((b) => [...b, ...aBurbujas(resp)]))
        .catch(() => toast.error("No se pudo detener. Revisa la conexión."))
      return
    }
    if (pensando) return
    const yo: Burbuja = { id: nuevoId(), de: "yo", texto: etiqueta ?? linea, aparte: true }
    const llamada = () => enviarAlAsistente(linea)
    if (nombre === "nuevo") {
      // Pantalla en blanco: lo anterior quedó guardado y se puede retomar.
      void turno(null, llamada, { aplicar: (_, resp) => resp })
    } else if (nombre === "deshacer") {
      void turno(null, llamada, { aplicar: (b, resp) => [...sinUltimoIntercambio(b), ...resp] })
    } else if (nombre === "retomar") {
      void turno(yo, llamada, { luego: (resp) => void pintarActual(resp) })
    } else {
      void turno(yo, llamada)
    }
  }

  function enviar(t = texto) {
    const limpio = t.trim()
    if (comandoDe(limpio)) {
      setTexto("")
      comando(limpio)
      return
    }
    if (pensando || preparando) return
    if (adjuntos.length > 0) {
      const fotos = adjuntos
      const id = nuevoId()
      miniaturas.current.set(
        id,
        fotos.map((f) => f.url),
      )
      setAdjuntos([])
      setTexto("")
      void turno(
        { id, de: "yo", texto: limpio, fotos: fotos.length },
        () =>
          enviarFotosAlAsistente(
            fotos.map((f) => f.blob),
            limpio,
          ),
        { limite: LIMITE_FOTOS_MS },
      )
      return
    }
    if (!limpio) return
    setTexto("")
    void turno({ id: nuevoId(), de: "yo", texto: limpio }, () => enviarAlAsistente(limpio))
  }

  async function elegirFotos(archivos: FileList | null) {
    if (!archivos || archivos.length === 0) return
    const libres = MAX_FOTOS - adjuntos.length
    const elegidas = [...archivos].filter((a) => a.type.startsWith("image/"))
    if (elegidas.length > libres) toast.message(`Caben ${MAX_FOTOS} fotos por mensaje; tomé las primeras.`)
    setPreparando(true)
    try {
      const listas = await Promise.all(elegidas.slice(0, Math.max(0, libres)).map((a) => prepararFoto(a)))
      setAdjuntos((xs) => [...xs, ...listas.map((blob) => ({ id: nuevoId(), blob, url: URL.createObjectURL(blob) }))])
    } finally {
      setPreparando(false)
      if (selector.current) selector.current.value = ""
    }
  }

  function quitarFoto(id: string) {
    setAdjuntos((xs) => {
      const fuera = xs.find((x) => x.id === id)
      if (fuera) URL.revokeObjectURL(fuera.url)
      return xs.filter((x) => x.id !== id)
    })
  }

  async function empezarGrabacion() {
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
        void turno({ id: nuevoId(), de: "yo", texto: "Nota de voz", audioSeg: seg }, () => enviarAlAsistente("", blob))
      }
      grabador.current = rec
      inicio.current = Date.now()
      rec.start()
      setGrabando({ desde: inicio.current })
    } catch {
      toast.error("No se pudo usar el micrófono. Revisa el permiso de la app.")
    }
  }

  function terminarGrabacion(cancelar = false) {
    cancelado.current = cancelar
    grabador.current?.stop()
  }

  function apretar(b: Burbuja, accion: string, etiqueta: string) {
    if (pensando) return
    setBurbujas((xs) => xs.map((x) => (x.id === b.id ? { ...x, usado: true } : x)))
    void turno({ id: nuevoId(), de: "yo", texto: etiqueta.replace(/^\W+\s*/, ""), aparte: true }, () =>
      accionAsistente(accion),
    )
  }

  function elegirSugerencia(c: Comando) {
    if (c.conDato && c.nombre !== "nuevo") {
      setTexto(`/${c.nombre} `)
      caja.current?.focus()
      return
    }
    setTexto("")
    comando(`/${c.nombre}`)
  }

  const seg = grabando ? Math.floor((Date.now() - grabando.desde) / 1000) : 0
  const sug = grabando ? [] : sugerencias(texto)
  const hayAlgo = texto.trim().length > 0 || adjuntos.length > 0

  return (
    <div className="mx-auto flex min-h-[calc(100svh-12rem)] max-w-2xl flex-col">
      <header className="flex items-end justify-between gap-3">
        <div>
          <h1 className="text-[32px] leading-none font-black tracking-tight">Asistente</h1>
          <p className="mt-1 text-[15px] font-semibold text-c-tenue">Escríbele, mándale un audio o fotos.</p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={anotar}
            className="c-boton inline-flex h-9 items-center gap-1.5 bg-c-sup px-3 text-[14px] font-bold whitespace-nowrap"
          >
            <PenLine className="size-4" aria-hidden />
            Anotar
          </button>
          <button
            type="button"
            aria-label="Empezar una conversación nueva"
            title="Conversación nueva"
            disabled={pensando}
            onClick={() => comando("/nuevo")}
            className="c-boton inline-flex size-9 items-center justify-center bg-c-sup disabled:opacity-50"
          >
            <SquarePen className="size-4" />
          </button>
          <button
            type="button"
            aria-label="Más opciones de la conversación"
            title="Más"
            onClick={() => setMenu(true)}
            className="c-boton inline-flex size-9 items-center justify-center bg-c-sup"
          >
            <MoreHorizontal className="size-4" />
          </button>
        </div>
      </header>

      <div className="flex-1 space-y-3 py-5" aria-live="polite">
        {burbujas.length === 0 ? (
          <div className="space-y-3">
            <p className="text-[15px] font-medium text-c-tenue">Por ejemplo:</p>
            <div className="flex flex-wrap gap-2">
              {SUGERENCIAS.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => enviar(s)}
                  className="c-boton bg-c-sup px-3 py-2 text-left text-[15px] font-bold"
                >
                  {s}
                </button>
              ))}
            </div>
            <p className="text-[14px] font-medium text-c-tenue">
              También puedes mandar varias fotos juntas (órdenes, recibos) y decir qué hacer con ellas. Escribe «/» para
              ver los comandos de la conversación.
            </p>
          </div>
        ) : null}
        {burbujas.map((b) => {
          const fotos = miniaturas.current.get(b.id)
          return (
            <Fragment key={b.id}>
              <div className={cn("flex", b.de === "yo" ? "justify-end" : "justify-start")}>
                <div
                  className={cn(
                    "max-w-[85%] space-y-2.5 rounded-[6px] border-[2.5px] border-c-borde px-3.5 py-2.5",
                    b.de === "yo" ? "bg-c-amarillo text-c-sobre" : b.error ? "bg-c-coral text-c-sobre" : "bg-c-sup",
                    "shadow-[3px_3px_0_var(--c-sombra)]",
                  )}
                >
                  {b.fotos ? (
                    fotos ? (
                      <div className="flex flex-wrap gap-1.5">
                        {fotos.map((u, i) => (
                          <img
                            key={u}
                            src={u}
                            alt={`Foto ${i + 1} de ${fotos.length}`}
                            className="size-16 rounded-[4px] border-2 border-c-borde object-cover"
                          />
                        ))}
                      </div>
                    ) : (
                      <p className="flex items-center gap-1.5 text-[15px] font-bold">
                        <Images className="size-4" aria-hidden />
                        {b.fotos === 1 ? "1 foto" : `${b.fotos} fotos`}
                      </p>
                    )
                  ) : null}
                  {b.audioSeg != null ? (
                    <p className="flex items-center gap-1.5 text-[15px] font-bold">
                      <Mic className="size-4" aria-hidden />
                      Nota de voz{b.audioSeg > 0 ? ` (${b.audioSeg} s)` : ""}
                    </p>
                  ) : b.de === "memex" ? (
                    <TextoAsistente texto={b.texto} />
                  ) : b.texto ? (
                    <p className="text-[16px] leading-snug whitespace-pre-line">{b.texto}</p>
                  ) : null}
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
              </div>
              {b.vistas?.map((v, i) => (
                <VistaChat key={i} v={v} />
              ))}
            </Fragment>
          )
        })}
        {pensando ? (
          <div className="flex items-center justify-start gap-2">
            <p className="rounded-[6px] border-[2.5px] border-dashed border-c-borde px-3.5 py-2.5 text-[15px] font-bold text-c-tenue">
              Pensando…
            </p>
            <button
              type="button"
              onClick={() => comando("/parar")}
              className="c-boton inline-flex h-10 items-center gap-1.5 bg-c-sup px-3 text-[14px] font-extrabold"
            >
              <Square className="size-3.5" fill="currentColor" aria-hidden />
              Detener
            </button>
          </div>
        ) : null}
        <div ref={fin} />
      </div>

      <div className="sticky bottom-[calc(76px+env(safe-area-inset-bottom))] z-20 space-y-2 bg-c-fondo pt-2 pb-1 md:bottom-4">
        {sug.length > 0 ? (
          <div className="c-caja max-h-56 divide-y-2 divide-c-borde overflow-y-auto bg-c-sup" role="listbox">
            {sug.map((c) => (
              <button
                key={c.nombre}
                type="button"
                role="option"
                aria-selected={false}
                onClick={() => elegirSugerencia(c)}
                className="flex w-full items-baseline gap-2 px-3 py-2 text-left hover:bg-c-suave"
              >
                <span className="text-[15px] font-extrabold">/{c.nombre}</span>
                <span className="min-w-0 flex-1 truncate text-[14px] font-medium text-c-tenue">{c.que}</span>
              </button>
            ))}
          </div>
        ) : null}
        {adjuntos.length > 0 || preparando ? (
          <div className="flex flex-wrap items-center gap-2">
            {adjuntos.map((a, i) => (
              <div key={a.id} className="relative">
                <img
                  src={a.url}
                  alt={`Foto ${i + 1} por enviar`}
                  className="size-16 rounded-[6px] border-[2.5px] border-c-borde object-cover"
                />
                <button
                  type="button"
                  aria-label={`Quitar la foto ${i + 1}`}
                  onClick={() => quitarFoto(a.id)}
                  className="absolute -top-2 -right-2 inline-flex size-6 items-center justify-center rounded-full border-2 border-c-borde bg-c-sup"
                >
                  <X className="size-3.5" strokeWidth={3} />
                </button>
              </div>
            ))}
            {preparando ? <span className="text-[14px] font-bold text-c-tenue">Preparando…</span> : null}
          </div>
        ) : null}
        <form
          className="flex items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            enviar()
          }}
        >
          <input
            ref={selector}
            type="file"
            accept="image/*"
            multiple
            hidden
            onChange={(e) => void elegirFotos(e.target.files)}
          />
          {grabando ? (
            <div className="c-caja flex min-h-12 flex-1 items-center gap-3 bg-c-coral px-3 text-c-sobre">
              <span className="size-3 animate-pulse rounded-full bg-c-sobre" aria-hidden />
              <span className="c-cond text-[18px] font-extrabold">
                {Math.floor(seg / 60)}:{String(seg % 60).padStart(2, "0")}
              </span>
              <span className="text-[14px] font-bold">Grabando</span>
              <button
                type="button"
                aria-label="Cancelar la grabación"
                onClick={() => terminarGrabacion(true)}
                className="ml-auto inline-flex size-9 items-center justify-center rounded-[6px] border-2 border-c-borde bg-c-sup text-c-tinta"
              >
                <X className="size-4" />
              </button>
            </div>
          ) : (
            <>
              <button
                type="button"
                aria-label="Adjuntar fotos"
                title="Adjuntar fotos"
                disabled={adjuntos.length >= MAX_FOTOS || preparando}
                onClick={() => selector.current?.click()}
                className="c-boton flex size-12 shrink-0 items-center justify-center bg-c-sup disabled:opacity-50"
              >
                <ImagePlus className="size-5" strokeWidth={2.5} />
              </button>
              <textarea
                ref={caja}
                value={texto}
                onChange={(e) => setTexto(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault()
                    enviar()
                  }
                }}
                rows={1}
                placeholder={adjuntos.length > 0 ? "Di qué hacer con las fotos (opcional)…" : "Escribe algo…"}
                aria-label="Mensaje para el asistente"
                className="max-h-36 min-h-12 flex-1 resize-none rounded-[6px] border-[2.5px] border-c-borde bg-c-sup px-3 py-2.5 text-[16px] outline-none focus-visible:shadow-[3px_3px_0_var(--c-azul)] [field-sizing:content]"
              />
            </>
          )}
          {hayAlgo && !grabando ? (
            <button
              type="submit"
              disabled={(pensando && comandoDe(texto) !== "parar") || preparando}
              aria-label="Enviar"
              className="c-boton flex size-12 shrink-0 items-center justify-center bg-c-amarillo text-c-sobre disabled:opacity-50"
            >
              <Send className="size-5" strokeWidth={2.5} />
            </button>
          ) : (
            <button
              type="button"
              disabled={pensando}
              aria-label={grabando ? "Terminar y enviar el audio" : "Grabar una nota de voz"}
              onClick={() => (grabando ? terminarGrabacion() : void empezarGrabacion())}
              className={cn(
                "c-boton flex size-12 shrink-0 items-center justify-center disabled:opacity-50",
                grabando ? "bg-c-tinta text-c-sup" : "bg-c-amarillo text-c-sobre",
              )}
            >
              {grabando ? (
                <Square className="size-5" fill="currentColor" />
              ) : (
                <Mic className="size-5" strokeWidth={2.5} />
              )}
            </button>
          )}
        </form>
      </div>

      <Hoja abierto={menu} onCerrar={() => setMenu(false)} titulo="Conversación">
        <div className="space-y-4 pt-2">
          <Opciones>
            <Opcion
              icono={<SquarePen />}
              detalle="Empieza de cero; esta queda guardada"
              onClick={() => {
                setMenu(false)
                comando("/nuevo")
              }}
            >
              Conversación nueva
            </Opcion>
            <Opcion
              icono={<History />}
              detalle="Volver a una de antes"
              onClick={() => {
                setMenu(false)
                setLista(true)
              }}
            >
              Conversaciones anteriores
            </Opcion>
          </Opciones>
          <Opciones>
            <Opcion
              icono={<Undo2 />}
              detalle="Saca de la conversación el último intercambio"
              onClick={() => {
                setMenu(false)
                comando("/deshacer")
              }}
            >
              Deshacer lo último
            </Opcion>
            <Opcion
              icono={<RotateCcw />}
              detalle="Vuelve a preguntar lo último que dijiste"
              onClick={() => {
                setMenu(false)
                comando("/reintentar", "Repetir mi último mensaje")
              }}
            >
              Repetir mi último mensaje
            </Opcion>
            <Opcion
              icono={<ListCollapse />}
              detalle="Resume lo conversado para aligerarlo"
              onClick={() => {
                setMenu(false)
                comando("/compactar", "Resumir lo conversado")
              }}
            >
              Resumir lo conversado
            </Opcion>
            <Opcion
              icono={<Info />}
              detalle="Qué recuerda y qué hay sin confirmar"
              onClick={() => {
                setMenu(false)
                comando("/estado", "¿Qué recuerdas de esta conversación?")
              }}
            >
              Estado de la conversación
            </Opcion>
          </Opciones>
        </div>
      </Hoja>

      <Conversaciones
        abierto={lista}
        onCerrar={() => setLista(false)}
        onElegir={(c) => {
          setLista(false)
          comando(`/retomar id:${c.id}`, `Retomar «${c.titulo || "sin título"}»`)
        }}
      />
    </div>
  )
}

/** La hoja con las conversaciones guardadas: tocar una vuelve a ella. */
function Conversaciones({
  abierto,
  onCerrar,
  onElegir,
}: {
  abierto: boolean
  onCerrar: () => void
  onElegir: (c: ConversacionGuardada) => void
}) {
  return (
    <Hoja
      abierto={abierto}
      onCerrar={onCerrar}
      titulo="Conversaciones"
      subtitulo="Toca una para volver a ella. La de ahora queda guardada."
    >
      {/* Se monta al abrir: así la lista se pide cada vez, y no antes. */}
      {abierto ? <ListaConversaciones onElegir={onElegir} /> : null}
    </Hoja>
  )
}

function ListaConversaciones({ onElegir }: { onElegir: (c: ConversacionGuardada) => void }) {
  const estado = useAsync(() => conversacionesAsistente(), [])
  return (
    <>
      <div className="px-4 pt-2">
        {estado.error ? (
          <ErrorCarga mensaje={estado.error} reintentar={estado.reload} />
        ) : !estado.data ? (
          <Cargando filas={3} />
        ) : estado.data.length === 0 ? (
          <Vacio>Todavía no hay conversaciones guardadas.</Vacio>
        ) : (
          <div className="c-caja divide-y-2 divide-c-borde overflow-hidden bg-c-sup">
            {estado.data.map((c) => (
              <button
                key={c.id}
                type="button"
                disabled={c.actual}
                onClick={() => onElegir(c)}
                className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-c-suave disabled:hover:bg-transparent"
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[17px] font-bold">{c.titulo || "Sin título"}</span>
                  <span className="block text-[14px] font-medium text-c-tenue">
                    {c.turnos === 1 ? "1 intercambio" : `${c.turnos} intercambios`} · {cuando(c.ultima)}
                  </span>
                </span>
                {c.actual ? (
                  <span className="shrink-0 rounded-[4px] border-2 border-c-borde px-1.5 py-0.5 text-[12px] font-extrabold">
                    Ahora
                  </span>
                ) : null}
              </button>
            ))}
          </div>
        )}
      </div>
    </>
  )
}
