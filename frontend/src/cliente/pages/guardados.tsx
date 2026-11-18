// «Guardados»: lo que se mandó para revisar después (un enlace compartido desde otra app, una nota
// suelta). Lo más reciente arriba; tocar abre el enlace, el visto lo saca de «Por revisar». Arriba
// se puede pegar un enlace o escribir una nota a mano. Lo que no alcanzó al PC se ve arriba como
// «esperando» y entra solo cuando vuelve la conexión. Sin temas ni carpetas, a propósito.
import { useEffect, useRef, useState } from "react"
import { Check, Clock, ExternalLink, RotateCcw, Search, Trash2 } from "lucide-react"
import { toast } from "sonner"
import { useAsync } from "@/lib/use-async"
import { cn } from "@/lib/utils"
import { hoyIso, nombreDia, zonaActual } from "../dias"
import {
  borrarGuardado,
  buscarEnEspera,
  fetchGuardados,
  guardar,
  marcarGuardado,
  nombreDe,
  quitarDeCola,
  useEnEspera,
  vistaDeEspera,
  type EnEspera,
  type EstadoGuardado,
  type Guardado,
} from "../guardados"
import { useRecarga } from "../recarga"
import { Cargando, ErrorCarga, Lista, Vacio } from "../ui"

const campo =
  "h-12 w-full rounded-[6px] border-[2.5px] border-c-borde bg-c-sup px-3 text-[17px] font-medium outline-none focus-visible:shadow-[3px_3px_0_var(--c-azul)]"

const AVISO: Record<"guardado" | "repetido" | "en_cola", string> = {
  guardado: "Guardado",
  repetido: "Ya lo tenías; subió al principio",
  en_cola: "Sin conexión con tu PC: se guardará al volver",
}

function cuando(iso: string, hoy: string): string {
  const dia = hoyIso(new Date(iso), zonaActual())
  return nombreDia(dia, hoy)
}

function Fila({
  g,
  hoy,
  onEstado,
  onBorrar,
}: {
  g: Guardado
  hoy: string
  onEstado: (g: Guardado, estado: EstadoGuardado) => void
  onBorrar: (g: Guardado) => void
}) {
  const nombre = nombreDe(g)
  // La nota se muestra aparte solo si no es ya el nombre de la fila.
  const nota = g.texto.trim() && g.texto.trim() !== nombre ? g.texto.trim() : ""
  const pie = [g.sitio, cuando(g.creado, hoy)].filter(Boolean).join(" · ")
  const cuerpo = (
    <>
      <p className="line-clamp-2 text-[16px] leading-snug font-bold break-words">
        {nombre}
        {g.url ? <ExternalLink className="ml-1.5 inline size-3.5 align-baseline text-c-tenue" aria-hidden /> : null}
      </p>
      {g.descripcion ? (
        <p className="mt-0.5 line-clamp-2 text-[14px] leading-snug break-words text-c-tenue">{g.descripcion}</p>
      ) : null}
      {nota ? <p className="mt-1 line-clamp-3 text-[14px] leading-snug font-medium break-words">«{nota}»</p> : null}
      <p className="mt-1 text-[13px] font-medium text-c-tenue">{pie}</p>
    </>
  )
  return (
    <div className="flex items-start gap-2 px-4 py-3">
      {g.url ? (
        <a href={g.url} target="_blank" rel="noopener noreferrer" className="min-w-0 flex-1">
          {cuerpo}
        </a>
      ) : (
        <div className="min-w-0 flex-1">{cuerpo}</div>
      )}
      <div className="flex shrink-0 items-center gap-1.5">
        {g.estado === "por_revisar" ? (
          <button
            type="button"
            onClick={() => onEstado(g, "visto")}
            title="Ya lo vi"
            aria-label={`Marcar como visto: ${nombre}`}
            className="c-boton flex size-10 items-center justify-center bg-c-sup"
          >
            <Check className="size-5" strokeWidth={3} />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => onEstado(g, "por_revisar")}
            title="Volver a «Por revisar»"
            aria-label={`Volver a por revisar: ${nombre}`}
            className="c-boton flex size-10 items-center justify-center bg-c-sup"
          >
            <RotateCcw className="size-[18px]" strokeWidth={2.5} />
          </button>
        )}
        <button
          type="button"
          onClick={() => onBorrar(g)}
          title="Borrar"
          aria-label={`Borrar: ${nombre}`}
          className="flex size-10 items-center justify-center rounded-[6px] border-2 border-transparent text-c-tenue hover:border-c-borde hover:text-c-tinta"
        >
          <Trash2 className="size-[18px]" />
        </button>
      </div>
    </div>
  )
}

/** Algo que todavía no llegó al PC: se ve y se puede abrir o borrar, pero no marcar como visto. */
function FilaEnEspera({ e, hoy, onBorrar }: { e: EnEspera; hoy: string; onBorrar: (e: EnEspera) => void }) {
  const { url, nombre } = vistaDeEspera(e)
  const cuerpo = (
    <>
      <p className="line-clamp-2 text-[16px] leading-snug font-bold break-words">
        {nombre}
        {url ? <ExternalLink className="ml-1.5 inline size-3.5 align-baseline text-c-tenue" aria-hidden /> : null}
      </p>
      <p className="mt-1 flex items-center gap-1.5 text-[13px] font-bold text-c-tenue">
        <Clock className="size-3.5 shrink-0" strokeWidth={2.5} aria-hidden />
        <span>
          Esperando conexión con tu PC
          {e.desde ? <span className="font-medium"> · {cuando(e.desde, hoy)}</span> : null}
        </span>
      </p>
    </>
  )
  return (
    <div className="flex items-start gap-2 px-4 py-3">
      {url ? (
        <a href={url} target="_blank" rel="noopener noreferrer" className="min-w-0 flex-1">
          {cuerpo}
        </a>
      ) : (
        <div className="min-w-0 flex-1">{cuerpo}</div>
      )}
      <button
        type="button"
        onClick={() => onBorrar(e)}
        title="Borrar"
        aria-label={`Borrar: ${nombre}`}
        className="flex size-10 shrink-0 items-center justify-center rounded-[6px] border-2 border-transparent text-c-tenue hover:border-c-borde hover:text-c-tinta"
      >
        <Trash2 className="size-[18px]" />
      </button>
    </div>
  )
}

export function GuardadosPage() {
  const hoy = hoyIso()
  const { version, recargar } = useRecarga()
  const [estado, setEstado] = useState<EstadoGuardado>("por_revisar")
  const [buscar, setBuscar] = useState("")
  const [q, setQ] = useState("")
  const [nuevo, setNuevo] = useState("")
  const [enviando, setEnviando] = useState(false)
  const [fuera, setFuera] = useState<Set<number>>(new Set())
  // La búsqueda espera a que se deje de escribir.
  useEffect(() => {
    const t = window.setTimeout(() => setQ(buscar), 300)
    return () => window.clearTimeout(t)
  }, [buscar])
  const lista = useAsync(() => fetchGuardados(estado, q), [version, estado, q])
  const items = (lista.data?.items ?? []).filter((g) => !fuera.has(g.id))
  // Lo que espera en el dispositivo va arriba de «Por revisar», lo más nuevo primero.
  const enEspera = useEnEspera()
  const esperando = estado === "por_revisar" ? buscarEnEspera(enEspera, q).slice().reverse() : []
  // Cuando algo sale de la cola es que entró al PC: la lista se vuelve a pedir para mostrarlo.
  const cuantosEsperaban = useRef(enEspera.length)
  const recargarLista = lista.reload
  useEffect(() => {
    if (enEspera.length < cuantosEsperaban.current) recargarLista()
    cuantosEsperaban.current = enEspera.length
  }, [enEspera.length, recargarLista])

  const sacar = (id: number) => setFuera((s) => new Set(s).add(id))
  const devolver = (id: number) =>
    setFuera((s) => {
      const next = new Set(s)
      next.delete(id)
      return next
    })

  async function agregar() {
    const texto = nuevo.trim()
    if (!texto || enviando) return
    setEnviando(true)
    try {
      const r = await guardar({ texto, titulo: "", origen: "nota" })
      if (r === "en_cola") toast.info(AVISO[r])
      else toast.success(AVISO[r])
      setNuevo("")
      setEstado("por_revisar")
      recargar()
    } catch (e) {
      toast.error(`No se pudo guardar: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setEnviando(false)
    }
  }

  async function cambiar(g: Guardado, a: EstadoGuardado) {
    sacar(g.id)
    try {
      await marcarGuardado(g.id, a)
      recargar()
    } catch (e) {
      devolver(g.id)
      toast.error(`No se pudo cambiar: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  async function borrar(g: Guardado) {
    if (!window.confirm(`¿Borrar «${nombreDe(g).slice(0, 80)}»?`)) return
    sacar(g.id)
    try {
      await borrarGuardado(g.id)
      recargar()
    } catch (e) {
      devolver(g.id)
      toast.error(`No se pudo borrar: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  function borrarEnEspera(e: EnEspera) {
    if (!window.confirm(`¿Borrar «${vistaDeEspera(e).nombre.slice(0, 80)}»? Todavía no se había guardado.`)) return
    quitarDeCola(e.id)
  }

  const pestanas: { key: EstadoGuardado; label: string; n: number | undefined }[] = [
    { key: "por_revisar", label: "Por revisar", n: (lista.data?.porRevisar ?? 0) + enEspera.length },
    { key: "visto", label: "Vistos", n: lista.data?.vistos },
  ]

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <div>
        <h1 className="text-[28px] leading-tight font-black tracking-tight">Guardados</h1>
        <p className="mt-1 text-[15px] font-medium text-c-tenue">
          Lo que mandas para revisar después. Desde otra app: Compartir y eliges memex.
        </p>
      </div>

      <form
        className="flex gap-2"
        onSubmit={(ev) => {
          ev.preventDefault()
          void agregar()
        }}
      >
        <input
          className={campo}
          placeholder="Pega un enlace o escribe una nota"
          aria-label="Enlace o nota para guardar"
          value={nuevo}
          onChange={(e) => setNuevo(e.target.value)}
          maxLength={5000}
          enterKeyHint="done"
        />
        <button
          type="submit"
          disabled={!nuevo.trim() || enviando}
          className="c-boton shrink-0 bg-c-amarillo px-4 text-[16px] font-black text-c-sobre disabled:opacity-40"
        >
          {enviando ? "…" : "Guardar"}
        </button>
      </form>

      <div className="flex flex-wrap items-center gap-2">
        <div className="c-caja grid grid-cols-2 gap-1 bg-c-sup p-1 text-[15px]">
          {pestanas.map((p) => (
            <button
              key={p.key}
              type="button"
              onClick={() => setEstado(p.key)}
              aria-pressed={estado === p.key}
              className={cn(
                "h-9 rounded-[4px] border-2 px-3 font-extrabold whitespace-nowrap transition-colors",
                estado === p.key ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent text-c-tenue",
              )}
            >
              {p.label}
              {p.n ? <span className="c-cond ml-1.5">{p.n}</span> : null}
            </button>
          ))}
        </div>
        <label className="relative min-w-[10rem] flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-c-tenue" aria-hidden />
          <input
            type="search"
            className={cn(campo, "h-11 pl-9 text-[16px]")}
            placeholder="Buscar"
            aria-label="Buscar en guardados"
            value={buscar}
            onChange={(e) => setBuscar(e.target.value)}
          />
        </label>
      </div>

      {esperando.length > 0 ? (
        <Lista>
          {esperando.map((e) => (
            <FilaEnEspera key={e.id} e={e} hoy={hoy} onBorrar={borrarEnEspera} />
          ))}
        </Lista>
      ) : null}

      {lista.loading && !lista.data ? (
        <Cargando />
      ) : lista.error ? (
        <ErrorCarga mensaje={lista.error} reintentar={lista.reload} />
      ) : items.length > 0 ? (
        <Lista>
          {items.map((g) => (
            <Fila key={g.id} g={g} hoy={hoy} onEstado={(x, a) => void cambiar(x, a)} onBorrar={(x) => void borrar(x)} />
          ))}
        </Lista>
      ) : esperando.length === 0 ? (
        <Vacio>
          {q.trim()
            ? "Nada coincide con la búsqueda."
            : estado === "por_revisar"
              ? "No hay nada por revisar. Comparte un enlace desde otra app o pégalo arriba."
              : "Todavía no marcaste nada como visto."}
        </Vacio>
      ) : null}
    </div>
  )
}
