// «Organizar» un asunto desde la app: renombrarlo, meterlo en otro (o sacarlo), meter otro adentro,
// juntarlo con uno que es lo mismo, marcarlo importante, terminarlo/reabrirlo y borrarlo. Todo es
// palabra del dueño (el asignador y el agrupador no la pisan). Una hoja con un menú y, por acción,
// un paso propio; borrar y juntar piden confirmar en la misma hoja, sin diálogos del navegador.
import { useMemo, useState, type ReactNode } from "react"
import { useNavigate } from "react-router-dom"
import {
  ArrowLeft,
  CheckCheck,
  CornerDownRight,
  Flag,
  FolderInput,
  FolderOutput,
  Merge,
  Pencil,
  RotateCcw,
  Search,
  Trash2,
} from "lucide-react"
import { toast } from "sonner"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import {
  closeAsunto,
  deleteAsunto,
  fetchAsuntos,
  mergeAsuntos,
  renameAsunto,
  reopenAsunto,
  setAsuntoPriority,
  setPadreAsunto,
  type Asunto,
  type TareasAlCerrar,
} from "@/data/asuntos"
import { useAsync } from "@/lib/use-async"
import { cn } from "@/lib/utils"
import { Cargando, ErrorCarga } from "./ui"

type Paso = "menu" | "renombrar" | "mover" | "meter" | "juntar" | "terminar" | "borrar"

const campo =
  "h-12 w-full rounded-[6px] border-[2.5px] border-c-borde bg-c-sup px-3 text-[17px] font-medium outline-none focus-visible:shadow-[3px_3px_0_var(--c-azul)]"

function errorTexto(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

export function Organizar({
  abierto,
  onCerrar,
  asunto,
  descendientes,
  onCambio,
}: {
  abierto: boolean
  onCerrar: () => void
  asunto: Asunto
  /** Ids de los subasuntos: no puede colgarse de ellos (sería un ciclo). */
  descendientes: number[]
  onCambio: () => void
}) {
  return (
    <Sheet open={abierto} onOpenChange={(o) => (o ? null : onCerrar())}>
      <SheetContent
        side="bottom"
        className="cliente mx-auto max-h-[92svh] max-w-lg overflow-y-auto rounded-t-[10px] border-[2.5px] border-c-borde bg-c-sup pb-[max(1rem,env(safe-area-inset-bottom))]"
      >
        <SheetHeader className="pb-0">
          <SheetTitle className="text-[24px] font-black tracking-tight">Organizar</SheetTitle>
          <SheetDescription className="text-[15px] font-medium text-c-tenue">{asunto.name}</SheetDescription>
        </SheetHeader>
        <Pasos asunto={asunto} descendientes={descendientes} onCerrar={onCerrar} onCambio={onCambio} />
      </SheetContent>
    </Sheet>
  )
}

function Opcion({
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
      <span className="shrink-0">{icono}</span>
      <span className="min-w-0 flex-1">
        <span className="block text-[17px] font-bold">{children}</span>
        {detalle ? <span className="block text-[14px] font-medium text-c-tenue">{detalle}</span> : null}
      </span>
    </button>
  )
}

function Volver({ onClick }: { onClick: () => void }) {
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

function Boton({
  children,
  onClick,
  disabled,
  tono = "azul",
}: {
  children: string
  onClick: () => void
  disabled?: boolean
  tono?: "azul" | "coral"
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "c-boton h-12 w-full text-[17px] font-extrabold text-c-sobre disabled:opacity-50",
        tono === "azul" ? "bg-c-azul" : "bg-c-coral",
      )}
    >
      {children}
    </button>
  )
}

/** Se monta al abrir la hoja: arranca en el menú sin limpiar estado. */
function Pasos({
  asunto: a,
  descendientes,
  onCerrar,
  onCambio,
}: {
  asunto: Asunto
  descendientes: number[]
  onCerrar: () => void
  onCambio: () => void
}) {
  const navigate = useNavigate()
  const [paso, setPaso] = useState<Paso>("menu")
  const [enviando, setEnviando] = useState(false)
  const [nombre, setNombre] = useState(a.name)
  const [tareas, setTareas] = useState<TareasAlCerrar>("dejar")
  const [elegido, setElegido] = useState<Asunto | null>(null)
  const cerrado = a.status === "cerrado"

  async function hacer(accion: () => Promise<unknown>, exito: string, despues?: () => void) {
    setEnviando(true)
    try {
      await accion()
      toast.success(exito)
      onCambio()
      onCerrar()
      despues?.()
    } catch (e) {
      toast.error(`No se pudo: ${errorTexto(e)}`)
    } finally {
      setEnviando(false)
    }
  }

  const ir = (p: Paso) => () => {
    setElegido(null)
    setPaso(p)
  }

  if (paso === "renombrar") {
    const listo = nombre.trim().length > 0 && nombre.trim() !== a.name && !enviando
    return (
      <div className="space-y-4 px-4">
        <Volver onClick={ir("menu")} />
        <label className="block space-y-1.5">
          <span className="text-[15px] font-bold">Nombre</span>
          <input autoFocus value={nombre} onChange={(e) => setNombre(e.target.value)} className={campo} />
        </label>
        <Boton disabled={!listo} onClick={() => void hacer(() => renameAsunto(a.id, nombre.trim()), "Nombre cambiado")}>
          Guardar nombre
        </Boton>
      </div>
    )
  }

  if (paso === "mover" || paso === "meter" || paso === "juntar") {
    const excluir = new Set<number>([a.id])
    if (paso === "mover") {
      descendientes.forEach((d) => excluir.add(d))
      if (a.parentId != null) excluir.add(a.parentId)
    }
    if (paso === "meter") {
      descendientes.forEach((d) => excluir.add(d))
    }
    const titulo = {
      mover: a.parentId != null ? "¿A qué asunto lo mueves?" : "¿Dentro de qué asunto va?",
      meter: "¿Qué asunto va dentro de este?",
      juntar: "¿Con cuál es lo mismo?",
    }[paso]
    return (
      <div className="space-y-4 px-4">
        <Volver onClick={ir("menu")} />
        <p className="text-[17px] font-extrabold">{titulo}</p>
        {paso === "juntar" && elegido ? (
          <div className="space-y-3">
            <p className="text-[15px] leading-snug font-medium">
              «{a.name}» se junta dentro de «{elegido.name}»: sus mensajes, tareas, datos y subasuntos pasan a ese y
              este deja de aparecer.
            </p>
            <Boton
              disabled={enviando}
              onClick={() =>
                void hacer(
                  () => mergeAsuntos(elegido.id, a.id),
                  `Juntado con «${elegido.name}»`,
                  () => navigate(`/app/asuntos/${elegido.id}`, { replace: true }),
                )
              }
            >
              Juntar
            </Boton>
            <button
              type="button"
              onClick={() => setElegido(null)}
              className="w-full text-[15px] font-bold underline decoration-2 underline-offset-4"
            >
              Elegir otro
            </button>
          </div>
        ) : (
          <Selector
            excluir={excluir}
            onElegir={(o) => {
              if (paso === "juntar") setElegido(o)
              else if (paso === "mover")
                void hacer(() => setPadreAsunto(a.id, o.id), `Ahora está dentro de «${o.name}»`)
              else void hacer(() => setPadreAsunto(o.id, a.id), `«${o.name}» quedó dentro de este`)
            }}
          />
        )}
      </div>
    )
  }

  if (paso === "terminar") {
    const opciones: { key: TareasAlCerrar; label: string }[] = [
      { key: "dejar", label: "Dejar las tareas que falten" },
      { key: "completar", label: "Darlas por hechas" },
      { key: "cancelar", label: "Cancelarlas, ya no aplican" },
    ]
    return (
      <div className="space-y-4 px-4">
        <Volver onClick={ir("menu")} />
        <p className="text-[17px] font-extrabold">¿Qué pasa con lo que falta hacer?</p>
        <div className="space-y-2">
          {opciones.map((o) => (
            <button
              key={o.key}
              type="button"
              aria-pressed={tareas === o.key}
              onClick={() => setTareas(o.key)}
              className={cn(
                "c-caja w-full px-4 py-3 text-left text-[16px] font-bold",
                tareas === o.key ? "bg-c-amarillo text-c-sobre" : "bg-c-sup",
              )}
            >
              {o.label}
            </button>
          ))}
        </div>
        <Boton disabled={enviando} onClick={() => void hacer(() => closeAsunto(a.id, "", tareas), "Asunto terminado")}>
          Terminar asunto
        </Boton>
      </div>
    )
  }

  if (paso === "borrar") {
    const subs = Math.max(descendientes.length, a.children)
    return (
      <div className="space-y-4 px-4">
        <Volver onClick={ir("menu")} />
        <p className="text-[17px] font-extrabold">¿Borrar «{a.name}»?</p>
        <p className="text-[15px] leading-snug font-medium">
          No se puede deshacer. Las tareas quedan sueltas, sin asunto
          {subs > 0 ? `, y sus ${subs} subasuntos quedan sueltos también` : ""}. Si solo terminó, mejor «Terminar».
        </p>
        <Boton
          tono="coral"
          disabled={enviando}
          onClick={() =>
            void hacer(
              () => deleteAsunto(a.id),
              "Asunto borrado",
              () =>
                navigate(a.parentId != null ? `/app/asuntos/${a.parentId}` : "/app/pendientes?vista=asuntos", {
                  replace: true,
                }),
            )
          }
        >
          Borrar
        </Boton>
      </div>
    )
  }

  const icono = "size-5"
  return (
    <div className="c-caja mx-4 divide-y-2 divide-c-borde overflow-hidden bg-c-sup">
      <Opcion icono={<Pencil className={icono} />} onClick={ir("renombrar")}>
        Cambiar nombre
      </Opcion>
      <Opcion
        icono={<FolderInput className={icono} />}
        detalle={a.parentName ? `Ahora está dentro de «${a.parentName}»` : undefined}
        onClick={ir("mover")}
      >
        {a.parentId != null ? "Mover a otro asunto" : "Meter dentro de otro asunto"}
      </Opcion>
      {a.parentId != null ? (
        <Opcion
          icono={<FolderOutput className={icono} />}
          onClick={() => void hacer(() => setPadreAsunto(a.id, null), "Quedó como asunto suelto")}
        >
          {`Sacar de «${a.parentName ?? "su asunto"}»`}
        </Opcion>
      ) : null}
      <Opcion icono={<CornerDownRight className={icono} />} onClick={ir("meter")}>
        Meter otro asunto dentro de este
      </Opcion>
      <Opcion icono={<Merge className={icono} />} detalle="Si es el mismo con otro nombre" onClick={ir("juntar")}>
        Juntar con otro
      </Opcion>
      <Opcion
        icono={<Flag className={icono} />}
        onClick={() =>
          void hacer(
            () => setAsuntoPriority(a.id, a.priority === "alta" ? "normal" : "alta"),
            a.priority === "alta" ? "Ya no está marcado importante" : "Marcado importante",
          )
        }
      >
        {a.priority === "alta" ? "Quitar «importante»" : "Marcar importante"}
      </Opcion>
      {cerrado ? (
        <Opcion
          icono={<RotateCcw className={icono} />}
          onClick={() => void hacer(() => reopenAsunto(a.id), "Asunto reabierto")}
        >
          Reabrir
        </Opcion>
      ) : (
        <Opcion icono={<CheckCheck className={icono} />} onClick={ir("terminar")}>
          Terminar
        </Opcion>
      )}
      <Opcion icono={<Trash2 className={icono} />} peligro onClick={ir("borrar")}>
        Borrar
      </Opcion>
    </div>
  )
}

/** Buscar entre los asuntos vivos (abiertos y por confirmar) para elegir uno. */
export function Selector({ excluir, onElegir }: { excluir: Set<number>; onElegir: (a: Asunto) => void }) {
  const [q, setQ] = useState("")
  const lista = useAsync(() => fetchAsuntos({ statuses: ["abierto", "candidato"], limit: 300 }), [])
  const visibles = useMemo(() => {
    const t = q.trim().toLowerCase()
    return (lista.data?.items ?? [])
      .filter((o) => !excluir.has(o.id))
      .filter((o) => !t || o.name.toLowerCase().includes(t) || (o.parentName ?? "").toLowerCase().includes(t))
      .sort((x, y) => x.name.localeCompare(y.name, "es"))
  }, [lista.data, q, excluir])

  return (
    <div className="space-y-3">
      <label className="relative block">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2" aria-hidden />
        <input
          autoFocus
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Buscar asunto"
          aria-label="Buscar asunto"
          className={cn(campo, "pl-9")}
        />
      </label>
      {lista.error ? (
        <ErrorCarga mensaje={lista.error} reintentar={lista.reload} />
      ) : !lista.data ? (
        <Cargando filas={3} />
      ) : visibles.length === 0 ? (
        <p className="text-[15px] font-medium text-c-tenue">Ningún asunto coincide.</p>
      ) : (
        <div className="c-caja max-h-[45svh] divide-y-2 divide-c-borde overflow-y-auto bg-c-sup">
          {visibles.map((o) => (
            <button
              key={o.id}
              type="button"
              onClick={() => onElegir(o)}
              className="block w-full px-4 py-3 text-left hover:bg-c-suave"
            >
              <span className="block text-[16px] font-bold">{o.name}</span>
              {o.parentName ? (
                <span className="block text-[13px] font-medium text-c-tenue">dentro de {o.parentName}</span>
              ) : null}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
