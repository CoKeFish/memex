// La ficha de un asunto en la app: qué está pasando, de qué forma parte, sus subasuntos, lo que
// falta hacer, los datos que hay que tener a mano y lo último que pasó. Leer, completar tareas y
// organizar (renombrar, mover, juntar, terminar, borrar); investigar y lo técnico, en la consola.
import { useMemo, useState } from "react"
import { Link, useParams } from "react-router-dom"
import { ArrowLeft, Check, Copy, ExternalLink, Flag, FolderOpen, SlidersHorizontal } from "lucide-react"
import { toast } from "sonner"
import { fetchAsuntoStory, type AsuntoDato, type AsuntoHito } from "@/data/asuntos"
import { fetchTareas } from "@/data/tareas"
import { ASUNTO_KIND_LABEL } from "@/lib/asuntos"
import { useAsync } from "@/lib/use-async"
import { arbolDeAsuntos } from "../arbol"
import { NodoFila } from "../asuntos"
import { fechaCorta, hoyIso, plazo } from "../dias"
import { Documentos } from "../documentos"
import { Organizar } from "../organizar"
import { VerOrigen } from "../origen"
import { describirArbol, usePantalla } from "../pantalla"
import { useRecarga } from "../recarga"
import { Cargando, ErrorCarga, FilaTarea, Lista, Pastilla, Seccion, Vacio } from "../ui"

const MAX_HITOS = 6

function esUrl(v: string): boolean {
  return /^https?:\/\//i.test(v.trim())
}

function FilaDato({ d }: { d: AsuntoDato }) {
  const [copiado, setCopiado] = useState(false)
  async function copiar() {
    try {
      await navigator.clipboard.writeText(d.value)
      setCopiado(true)
      window.setTimeout(() => setCopiado(false), 1500)
    } catch {
      toast.error("No se pudo copiar.")
    }
  }
  return (
    <div className="flex items-center gap-3 px-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="text-[13px] font-bold text-c-tenue">{d.label}</p>
        {esUrl(d.value) ? (
          <a
            href={d.value}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-[16px] font-bold break-all underline decoration-2 underline-offset-4"
          >
            {d.value.replace(/^https?:\/\//, "")}
            <ExternalLink className="size-3.5 shrink-0" aria-hidden />
          </a>
        ) : (
          <p className="text-[16px] font-bold break-words">{d.value}</p>
        )}
      </div>
      <button
        type="button"
        onClick={() => void copiar()}
        aria-label={`Copiar ${d.label}`}
        className="c-boton inline-flex size-10 shrink-0 items-center justify-center bg-c-sup"
      >
        {copiado ? <Check className="size-4" /> : <Copy className="size-4" />}
      </button>
    </div>
  )
}

function FilaHito({ h }: { h: AsuntoHito }) {
  return (
    <div className="flex gap-3 px-4 py-3">
      <span className="c-cond w-16 shrink-0 pt-0.5 text-[15px] font-extrabold">
        {h.date ? fechaCorta(h.date) : "—"}
      </span>
      <div className="min-w-0 flex-1 space-y-1.5">
        <p className="text-[15px] leading-snug font-medium">{h.text}</p>
        {h.inboxId != null ? <VerOrigen ids={[h.inboxId]} /> : null}
      </div>
    </div>
  )
}

export function AsuntoPage() {
  const { id } = useParams<{ id: string }>()
  const asuntoId = Number(id)
  const hoy = hoyIso()
  const { version, recargar } = useRecarga()
  const [hechas, setHechas] = useState<Set<number>>(new Set())
  const [organizando, setOrganizando] = useState(false)
  const story = useAsync(() => fetchAsuntoStory(asuntoId), [asuntoId, version])
  const tareas = useAsync(() => fetchTareas({ asuntoId, status: "pendiente" }), [asuntoId, version])

  const subasuntos = useMemo(
    () => arbolDeAsuntos((story.data?.subasuntos ?? []).filter((s) => s.status !== "cerrado")),
    [story.data],
  )
  const cerrados = (story.data?.subasuntos ?? []).filter((s) => s.status === "cerrado")
  const hitos = useMemo(
    () =>
      [...(story.data?.hitos ?? [])]
        .filter((h) => h.text)
        .sort((a, b) => ((a.date ?? "") < (b.date ?? "") ? 1 : -1))
        .slice(0, MAX_HITOS),
    [story.data],
  )
  usePantalla(
    useMemo(() => {
      const s = story.data
      if (!s) return ""
      const a = s.asunto
      const partes = [
        `la ficha del asunto «${a.name}» (asunto ${a.id}, ${a.status})` +
          (a.parentId != null ? `, que está dentro de «${a.parentName ?? ""}» (asunto ${a.parentId})` : ""),
      ]
      if (subasuntos.length > 0) partes.push(`Subasuntos:\n${describirArbol(subasuntos)}`)
      const ts = (tareas.data ?? []).filter((t) => !hechas.has(t.id))
      if (ts.length > 0)
        partes.push(`Tareas pendientes:\n${ts.map((t) => `- «${t.title}» (tarea ${t.id})`).join("\n")}`)
      return partes.join("\n")
    }, [story.data, subasuntos, tareas.data, hechas]),
  )

  if (story.error) return <ErrorCarga mensaje={story.error} reintentar={story.reload} />
  if (!story.data) return <Cargando filas={4} />
  const a = story.data.asunto
  const fecha = a.dueOn ?? a.proximaFecha
  const p = fecha ? plazo(fecha, hoy) : null
  const pendientes = (tareas.data ?? []).filter((t) => !hechas.has(t.id))

  return (
    <div className="mx-auto max-w-2xl space-y-7">
      <header className="space-y-3">
        <div className="flex items-center justify-between gap-3">
          <Link
            to={a.parentId != null ? `/app/asuntos/${a.parentId}` : "/app/pendientes?vista=asuntos"}
            className="inline-flex min-w-0 items-center gap-1.5 text-[15px] font-bold underline decoration-2 underline-offset-4"
          >
            <ArrowLeft className="size-4 shrink-0" aria-hidden />
            <span className="truncate">{a.parentId != null ? (a.parentName ?? "Asunto") : "Asuntos"}</span>
          </Link>
          <button
            type="button"
            onClick={() => setOrganizando(true)}
            className="c-boton inline-flex h-10 shrink-0 items-center gap-1.5 bg-c-sup px-3 text-[15px] font-extrabold"
          >
            <SlidersHorizontal className="size-4" aria-hidden />
            Organizar
          </button>
        </div>
        <h1 className="text-[28px] leading-tight font-black tracking-tight">{a.name}</h1>
        <div className="flex flex-wrap items-center gap-2">
          <Pastilla tono="neutro">
            <FolderOpen className="mr-1 size-3.5" aria-hidden />
            {ASUNTO_KIND_LABEL[a.kind] ?? a.kind}
          </Pastilla>
          {a.status === "cerrado" ? <Pastilla tono="neutro">Terminado</Pastilla> : null}
          {p ? (
            <Pastilla tono={p.tono}>
              {a.dueOn ? "Vence" : "Próximo"}: {p.texto}
            </Pastilla>
          ) : null}
          {a.priority === "alta" ? (
            <Pastilla tono="neutro">
              <Flag className="mr-1 size-3.5" aria-hidden />
              Importante
            </Pastilla>
          ) : null}
        </div>
        {a.stateText ? <p className="text-[16px] leading-snug font-medium">{a.stateText}</p> : null}
        <Documentos
          ids={[...new Set(story.data.evidence.map((e) => e.inboxId))]}
          titulo={a.name}
          asuntoId={a.id}
          compacto={false}
        />
      </header>

      {subasuntos.length > 0 ? (
        <Seccion titulo="Dentro de este asunto" cuenta={subasuntos.length}>
          <Lista>
            {subasuntos.map((n) => (
              <NodoFila key={n.asunto.id} n={n} hoy={hoy} />
            ))}
          </Lista>
          {cerrados.length > 0 ? (
            <p className="text-[14px] font-medium text-c-tenue">
              Terminados: {cerrados.map((c) => c.name).join(" · ")}
            </p>
          ) : null}
        </Seccion>
      ) : null}

      <Seccion titulo="Por hacer" cuenta={pendientes.length}>
        {tareas.error ? (
          <ErrorCarga mensaje={tareas.error} reintentar={tareas.reload} />
        ) : !tareas.data ? (
          <Cargando filas={2} />
        ) : pendientes.length === 0 ? (
          <Vacio>No hay tareas pendientes en este asunto.</Vacio>
        ) : (
          <Lista>
            {pendientes.map((t) => (
              <FilaTarea
                key={t.id}
                t={{ ...t, asuntoName: null }}
                hoy={hoy}
                onCambio={(tid, hecha) =>
                  setHechas((prev) => {
                    const next = new Set(prev)
                    if (hecha) next.add(tid)
                    else next.delete(tid)
                    return next
                  })
                }
              />
            ))}
          </Lista>
        )}
      </Seccion>

      {story.data.datos.length > 0 ? (
        <Seccion titulo="Datos a mano" cuenta={story.data.datos.length}>
          <Lista>
            {story.data.datos.map((d) => (
              <FilaDato key={`${d.label}-${d.value}`} d={d} />
            ))}
          </Lista>
        </Seccion>
      ) : null}

      {hitos.length > 0 ? (
        <Seccion titulo="Lo último">
          <Lista>
            {hitos.map((h, i) => (
              <FilaHito key={`${h.evidenceId ?? h.notaId ?? i}`} h={h} />
            ))}
          </Lista>
        </Seccion>
      ) : null}

      <Link
        to={`/asuntos/${a.id}`}
        className="inline-flex items-center gap-1.5 text-[14px] font-bold text-c-tenue underline decoration-2 underline-offset-4"
      >
        Abrir en la consola
        <ExternalLink className="size-3.5" aria-hidden />
      </Link>

      <Organizar
        abierto={organizando}
        onCerrar={() => setOrganizando(false)}
        asunto={a}
        descendientes={(story.data.subasuntos ?? []).map((s) => s.id)}
        onCambio={recargar}
      />
    </div>
  )
}
