// «Documentos» de un evento o un asunto: el tiquete, la reserva, los pasajes. Arriba, los códigos
// que hay que tener a mano (reserva, tiquete) para copiarlos con un toque; debajo, cada mensaje con
// sus adjuntos. Todo se ve DENTRO de la app: el correo se lee entero (el itinerario de la
// aerolínea), un PDF se ve página a página como imagen y una foto, tal cual. En un asunto se puede
// subir el PDF que falte.
import { useEffect, useMemo, useRef, useState } from "react"
import { ArrowLeft, Check, Copy, ExternalLink, FileText, Files, Image as ImageIcon, Upload } from "lucide-react"
import { toast } from "sonner"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { cn } from "@/lib/utils"
import {
  fetchLectura,
  subirDocumento,
  urlDeAdjunto,
  type DocAdjunto,
  type DocCodigo,
  type DocLectura,
  type DocRelacionado,
} from "./datos"
import { fechaCorta, zonaActual } from "./dias"
import { partirEnlaces } from "./enlaces"
import { codigosDe, useDocumentos } from "./useDocumentos"

const TIPO: Record<string, string> = { reserva: "Reserva", tiquete: "Tiquete" }

function cuando(iso: string): string {
  const tz = zonaActual()
  const hora = new Intl.DateTimeFormat("es-CO", { timeZone: tz, hour: "2-digit", minute: "2-digit" }).format(
    new Date(iso),
  )
  const dia = new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(
    new Date(iso),
  )
  return `${fechaCorta(dia)}, ${hora}`
}

export function Codigo({ c }: { c: DocCodigo }) {
  const [copiado, setCopiado] = useState(false)
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard.writeText(c.valor).then(
          () => {
            setCopiado(true)
            window.setTimeout(() => setCopiado(false), 1500)
          },
          () => toast.error("No se pudo copiar."),
        )
      }}
      className="c-boton inline-flex h-10 items-center gap-2 bg-c-amarillo px-3 text-c-sobre"
      aria-label={`Copiar ${TIPO[c.tipo] ?? c.tipo} ${c.valor}`}
    >
      <span className="text-[12px] font-bold">{TIPO[c.tipo] ?? c.tipo}</span>
      <span className="c-cond text-[19px] font-extrabold tracking-wide">{c.valor}</span>
      {copiado ? <Check className="size-4" /> : <Copy className="size-4" />}
    </button>
  )
}

export function Volver({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-1.5 text-[15px] font-bold underline decoration-2 underline-offset-4"
    >
      <ArrowLeft className="size-4" aria-hidden />
      Volver
    </button>
  )
}

/** Un adjunto dentro de la app: imagen tal cual; PDF, una imagen por página; lo demás, descarga. */
export function VerAdjunto({ a }: { a: DocAdjunto }) {
  const [urls, setUrls] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const esPdf = a.contentType === "application/pdf"
  const esImagen = a.contentType.startsWith("image/")

  useEffect(() => {
    let vivo = true
    const creadas: string[] = []
    async function cargar() {
      try {
        if (esImagen) creadas.push(await urlDeAdjunto(a.id))
        else if (esPdf)
          for (let n = 1; n <= Math.min(a.paginas ?? 1, 20); n++) creadas.push(await urlDeAdjunto(a.id, n))
        if (vivo) setUrls([...creadas])
      } catch (e) {
        if (vivo) setError(e instanceof Error ? e.message : String(e))
      }
    }
    void cargar()
    return () => {
      vivo = false
      creadas.forEach((u) => URL.revokeObjectURL(u))
    }
  }, [a.id, a.paginas, esImagen, esPdf])

  async function descargar() {
    try {
      const u = await urlDeAdjunto(a.id)
      const link = document.createElement("a")
      link.href = u
      link.download = a.filename
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(u), 10_000)
    } catch (e) {
      toast.error(`No se pudo bajar: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  return (
    <div className="space-y-3">
      <p className="text-[17px] font-extrabold break-words">{a.filename}</p>
      {error ? <p className="text-[15px] font-bold text-c-coral">No se pudo abrir: {error}</p> : null}
      {(esPdf || esImagen) && urls.length === 0 && !error ? (
        <p className="text-[15px] font-semibold text-c-tenue">Cargando…</p>
      ) : null}
      {urls.map((u, i) => (
        <img
          key={u}
          src={u}
          alt={esPdf ? `${a.filename}, página ${i + 1}` : a.filename}
          className="c-caja w-full bg-white"
        />
      ))}
      <button
        type="button"
        onClick={() => void descargar()}
        className="c-boton h-11 w-full bg-c-sup text-[15px] font-extrabold"
      >
        Descargar el archivo
      </button>
    </div>
  )
}

export function Lectura({ id }: { id: number }) {
  const [doc, setDoc] = useState<DocLectura | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    fetchLectura(id).then(setDoc, (e: unknown) => setError(e instanceof Error ? e.message : String(e)))
  }, [id])
  if (error) return <p className="text-[15px] font-bold text-c-coral">No se pudo abrir: {error}</p>
  if (!doc) return <p className="text-[15px] font-semibold text-c-tenue">Cargando…</p>
  return (
    <div className="space-y-3">
      <div>
        <p className="text-[18px] leading-snug font-extrabold">{doc.asunto || "Mensaje"}</p>
        <p className="text-[14px] font-medium text-c-tenue">
          {doc.remitente} · {cuando(doc.fecha)}
        </p>
      </div>
      {doc.codigos.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {doc.codigos.map((c) => (
            <Codigo key={c.valor} c={c} />
          ))}
        </div>
      ) : null}
      <div className="c-caja bg-c-sup px-4 py-3 text-[15px] leading-relaxed break-words whitespace-pre-wrap">
        {doc.texto
          ? partirEnlaces(doc.texto).map((t, i) =>
              t.url ? (
                <a
                  key={i}
                  href={t.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-bold break-all underline decoration-2 underline-offset-2"
                >
                  {t.texto}
                </a>
              ) : (
                t.texto
              ),
            )
          : "Este mensaje no tiene texto."}
      </div>
    </div>
  )
}

export type VistaDoc = { tipo: "lista" } | { tipo: "leer"; id: number } | { tipo: "adjunto"; a: DocAdjunto }

export function Tarjeta({
  d,
  onLeer,
  onAdjunto,
}: {
  d: DocRelacionado
  onLeer: () => void
  onAdjunto: (a: DocAdjunto) => void
}) {
  return (
    <div className={cn("space-y-2.5 px-4 py-3.5", !d.esDocumento && "opacity-80")}>
      <div>
        <p className="text-[13px] font-bold text-c-tenue">
          {d.fuente} · {cuando(d.fecha)}
        </p>
        <p className="text-[16px] leading-snug font-bold">{d.asunto || "Mensaje"}</p>
        {d.remitente ? <p className="text-[14px] font-medium text-c-tenue">{d.remitente}</p> : null}
      </div>
      {d.codigos.length > 0 ? (
        <p className="text-[14px] font-semibold">
          {d.codigos.map((c) => `${TIPO[c.tipo] ?? c.tipo} ${c.valor}`).join(" · ")}
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {d.adjuntos.map((a) => (
          <button
            key={a.id}
            type="button"
            onClick={() => onAdjunto(a)}
            className="inline-flex h-9 max-w-full items-center gap-1.5 rounded-full border-2 border-c-borde bg-c-azul px-3 text-[14px] font-bold text-c-sobre"
          >
            {a.contentType.startsWith("image/") ? (
              <ImageIcon className="size-4 shrink-0" aria-hidden />
            ) : (
              <FileText className="size-4 shrink-0" aria-hidden />
            )}
            <span className="truncate">{a.filename}</span>
            {a.paginas && a.paginas > 1 ? <span className="shrink-0">({a.paginas} págs.)</span> : null}
          </button>
        ))}
        <button
          type="button"
          onClick={onLeer}
          className="inline-flex h-9 items-center gap-1.5 rounded-full border-2 border-c-borde bg-c-sup px-3 text-[14px] font-bold"
        >
          Leer aquí
        </button>
        {d.urlExterna ? (
          <a
            href={d.urlExterna}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex h-9 items-center gap-1.5 rounded-full border-2 border-c-borde bg-c-sup px-3 text-[14px] font-bold"
          >
            Abrir en {d.fuente}
            <ExternalLink className="size-3.5" aria-hidden />
          </a>
        ) : null}
      </div>
    </div>
  )
}

function Contenido({ ids, asuntoId }: { ids: number[]; asuntoId?: number | null }) {
  const { docs, error, recargar } = useDocumentos(ids)
  const [vista, setVista] = useState<VistaDoc>({ tipo: "lista" })
  const [subiendo, setSubiendo] = useState(false)
  const archivo = useRef<HTMLInputElement>(null)
  const codigos = useMemo(() => codigosDe(docs), [docs])

  async function subir(f: File) {
    setSubiendo(true)
    try {
      await subirDocumento(f, asuntoId ?? null)
      toast.success("Documento subido", { description: "Se está leyendo; en un momento aparece acá." })
      recargar()
    } catch (e) {
      toast.error(`No se pudo subir: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setSubiendo(false)
    }
  }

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

  return (
    <div className="space-y-4 px-4">
      {error ? <p className="text-[15px] font-bold text-c-coral">No se pudo cargar: {error}</p> : null}
      {!docs && !error ? <p className="text-[15px] font-semibold text-c-tenue">Cargando…</p> : null}
      {codigos.length > 0 ? (
        <div className="space-y-2">
          <p className="text-[15px] font-extrabold">Para tener a mano</p>
          <div className="flex flex-wrap gap-2">
            {codigos.map((c) => (
              <Codigo key={c.valor} c={c} />
            ))}
          </div>
        </div>
      ) : null}
      {docs && docs.length > 0 ? (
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
      ) : null}
      {docs && docs.length === 0 ? (
        <p className="text-[15px] font-medium text-c-tenue">No hay mensajes ni documentos guardados.</p>
      ) : null}
      {asuntoId != null ? (
        <>
          <input
            ref={archivo}
            type="file"
            accept=".pdf,.png,.jpg,.jpeg,.webp,.zip,application/pdf,image/*"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0]
              e.target.value = ""
              if (f) void subir(f)
            }}
          />
          <button
            type="button"
            disabled={subiendo}
            onClick={() => archivo.current?.click()}
            className="c-boton inline-flex h-11 w-full items-center justify-center gap-2 bg-c-sup text-[15px] font-extrabold disabled:opacity-50"
          >
            <Upload className="size-4" aria-hidden />
            {subiendo ? "Subiendo…" : "Subir un documento (tiquete, reserva…)"}
          </button>
        </>
      ) : null}
    </div>
  )
}

/** El botón «Documentos» y su hoja. `ids` = los mensajes de donde salió (evento) o la evidencia
 * (asunto); con `asuntoId` se puede subir un documento al asunto. */
export function Documentos({
  ids,
  titulo,
  asuntoId,
  compacto = true,
}: {
  ids: number[]
  titulo: string
  asuntoId?: number | null
  compacto?: boolean
}) {
  const [abierto, setAbierto] = useState(false)
  if (ids.length === 0 && asuntoId == null) return null
  return (
    <>
      <button
        type="button"
        onClick={() => setAbierto(true)}
        className={cn(
          "inline-flex items-center gap-1 border-2 border-c-borde bg-c-sup font-bold text-c-tinta",
          compacto ? "h-7 rounded-full px-2.5 text-[13px]" : "c-boton h-10 rounded-[6px] px-3 text-[15px]",
        )}
      >
        <Files className={compacto ? "size-3.5" : "size-4"} aria-hidden />
        Documentos{ids.length > 0 ? ` (${ids.length})` : ""}
      </button>
      <Sheet open={abierto} onOpenChange={setAbierto}>
        <SheetContent
          side="bottom"
          className="cliente mx-auto max-h-[92svh] max-w-lg overflow-y-auto rounded-t-[10px] border-[2.5px] border-c-borde bg-c-sup pb-[max(1rem,env(safe-area-inset-bottom))]"
        >
          <SheetHeader className="pb-0">
            <SheetTitle className="pr-8 text-[22px] leading-tight font-black tracking-tight">Documentos</SheetTitle>
            <SheetDescription className="text-[15px] font-medium text-c-tenue">{titulo}</SheetDescription>
          </SheetHeader>
          {abierto ? <Contenido ids={ids} asuntoId={asuntoId} /> : null}
        </SheetContent>
      </Sheet>
    </>
  )
}
