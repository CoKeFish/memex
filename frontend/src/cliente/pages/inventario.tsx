// «Colecciones»: colecciones de cosas para lo que se quiera llevar (la cocina, el armario, los
// libros leídos). Arriba se elige cuál se ve. Cada colección nace en blanco y define lo suyo en
// «Estados y campos»; si tiene estados, el de cada cosa se cambia en su fila, y tocar el nombre abre
// la ficha con lo demás. «Por comprar» aparece cuando alguna colección lleva compras: junta lo que
// está en un estado que manda a comprar, lo que bajó a su punto de aviso y lo que por su duración ya
// debe estar acabándose.
import { useMemo, useRef, useState } from "react"
import { Check, Plus, Settings2 } from "lucide-react"
import { toast } from "sonner"
import { useAsync } from "@/lib/use-async"
import { cn } from "@/lib/utils"
import { hoyIso } from "../dias"
import {
  anotarCosas,
  borrarColeccion,
  borrarCosa,
  cambiarColeccion,
  cambiarCosa,
  conAjustes,
  conEstado,
  contextoInventario,
  cosasDe,
  crearColeccion,
  fetchInventario,
  listaDeCompras,
  marcarComprado,
  partirNombres,
  porQue,
  resumen,
  todaviaHay,
  type Ajuste,
  type Cambios,
  type CambiosColeccion,
  type CampoDef,
  type Coleccion,
  type Cosa,
  type EstadoDef,
} from "../inventario"
import { HojaColeccion } from "../inventario-coleccion"
import { FichaCosa } from "../inventario-ficha"
import { usePantalla } from "../pantalla"
import { useRecarga } from "../recarga"
import { Cargando, ErrorCarga, Lista, Pastilla, Vacio } from "../ui"

const campo =
  "h-12 w-full min-w-0 rounded-[6px] border-[2.5px] border-c-borde bg-c-sup px-3 text-[17px] font-medium outline-none focus-visible:shadow-[3px_3px_0_var(--c-azul)]"

function mensaje(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

function Chip({
  activo,
  onClick,
  children,
  cuenta,
}: {
  activo: boolean
  onClick: () => void
  children: string
  cuenta?: number
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={activo}
      className={cn(
        "inline-flex h-10 items-center gap-1.5 rounded-full border-2 border-c-borde px-3.5 text-[15px] font-bold transition-colors",
        activo ? "bg-c-tinta text-c-sup" : "bg-c-sup hover:bg-c-suave",
      )}
    >
      {children}
      {cuenta ? <span className="c-cond text-[15px] font-extrabold">{cuenta}</span> : null}
    </button>
  )
}

/** Una cosa en la lista de compras: por qué está ahí y el botón de «ya lo compré». */
function FilaCompra({
  c,
  campos,
  hoy,
  onAbrir,
  onComprado,
  onTodaviaHay,
}: {
  c: Cosa
  campos: CampoDef[]
  hoy: string
  onAbrir: (c: Cosa) => void
  onComprado: (c: Cosa) => void
  onTodaviaHay: (c: Cosa) => void
}) {
  const motivo = porQue(c, hoy)
  const pie = [c.coleccion, resumen({ ...c, dura: null }, campos, hoy)].filter(Boolean).join(" · ")
  return (
    <div className="flex items-start gap-3 py-3 pr-3 pl-4">
      <div className="min-w-0 flex-1 space-y-1.5">
        <button type="button" onClick={() => onAbrir(c)} className="block w-full text-left">
          <span className="line-clamp-2 text-[17px] leading-snug font-bold break-words">{c.nombre}</span>
          <span className="mt-0.5 line-clamp-1 text-[14px] font-medium text-c-tenue">{pie}</span>
        </button>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          {motivo ? <Pastilla tono={motivo.tono === "firme" ? "hoy" : "neutro"}>{motivo.texto}</Pastilla> : null}
          {c.motivo === "por_acabarse" ? (
            <button
              type="button"
              onClick={() => onTodaviaHay(c)}
              className="text-[14px] font-bold underline decoration-2 underline-offset-4 hover:decoration-c-azul"
            >
              Todavía hay
            </button>
          ) : null}
        </div>
      </div>
      <button
        type="button"
        onClick={() => onComprado(c)}
        title="Ya lo compré"
        aria-label={`Ya lo compré: ${c.nombre}`}
        className="c-boton flex size-11 shrink-0 items-center justify-center bg-c-sup hover:bg-c-verde/40"
      >
        <Check className="size-5" strokeWidth={3} />
      </button>
    </div>
  )
}

/** Una cosa dentro de su colección: si la colección tiene estados, el suyo se elige ahí mismo. */
function FilaCosa({
  c,
  estados,
  campos,
  hoy,
  onAbrir,
  onEstado,
}: {
  c: Cosa
  estados: EstadoDef[]
  campos: CampoDef[]
  hoy: string
  onAbrir: (c: Cosa) => void
  onEstado: (c: Cosa, e: EstadoDef) => void
}) {
  const pie = resumen(c, campos, hoy)
  return (
    <div className="flex items-center gap-2 py-2.5 pr-3 pl-4">
      <button type="button" onClick={() => onAbrir(c)} className="min-w-0 flex-1 text-left">
        <span className="line-clamp-2 text-[16px] leading-snug font-bold break-words">{c.nombre}</span>
        {pie ? <span className="mt-0.5 line-clamp-1 text-[13px] font-medium text-c-tenue">{pie}</span> : null}
      </button>
      {estados.length > 0 ? (
        <select
          value={c.estadoId ?? ""}
          onChange={(ev) => {
            const e = estados.find((x) => x.id === Number(ev.target.value))
            if (e) onEstado(c, e)
          }}
          aria-label={`Estado de ${c.nombre}`}
          className={cn(
            "h-10 max-w-[56%] shrink-0 rounded-[6px] border-2 border-c-borde px-2 text-[14px] font-extrabold outline-none focus-visible:shadow-[3px_3px_0_var(--c-azul)]",
            c.comprar ? "bg-c-amarillo text-c-sobre" : "bg-c-sup text-c-tinta",
            c.estadoId == null && "text-c-tenue",
          )}
        >
          {c.estadoId == null ? (
            <option value="" disabled className="bg-c-sup text-c-tenue">
              Sin estado
            </option>
          ) : null}
          {estados.map((e) => (
            <option key={e.id} value={e.id} className="bg-c-sup text-c-tinta">
              {e.nombre}
            </option>
          ))}
        </select>
      ) : null}
    </div>
  )
}

export function InventarioPage() {
  const hoy = hoyIso()
  const { version } = useRecarga()
  // Cuántas escrituras de esta pantalla ya confirmó el servidor: cada carga anota con cuántas
  // salió, para saber qué cambios ya trae y cuáles hay que seguir mostrando encima.
  const sello = useRef(0)
  const carga = useAsync(async () => {
    const con = sello.current
    return { ...(await fetchInventario()), sello: con }
  }, [version])
  const [ajustes, setAjustes] = useState<Map<number, Ajuste>>(new Map())
  const cosas = useMemo(
    () => conAjustes(carga.data?.cosas ?? [], ajustes, carga.data?.sello ?? -1),
    [carga.data, ajustes],
  )
  const colecciones = useMemo(() => carga.data?.colecciones ?? [], [carga.data])
  const compras = useMemo(() => listaDeCompras(cosas, colecciones), [cosas, colecciones])

  /** Qué eligió ver la persona: "comprar" = la lista de compras; un número = esa colección;
   * null = todavía nada (se muestra la lista de compras si alguna colección la lleva; si no, la
   * primera colección). */
  const [elegida, setVista] = useState<number | "comprar" | null>(null)
  const hayCompras = colecciones.some((col) => col.compras) || compras.length > 0
  const porDefecto = hayCompras ? "comprar" : (colecciones[0]?.id ?? "comprar")
  const pedida = elegida ?? porDefecto
  // Una colección borrada o la lista de compras que ya no existe: se vuelve a lo de siempre.
  const vista: number | null =
    pedida === "comprar"
      ? hayCompras
        ? null
        : (colecciones[0]?.id ?? null)
      : colecciones.some((col) => col.id === pedida)
        ? pedida
        : null
  const [creando, setCreando] = useState(false)
  const [nombreNuevo, setNombreNuevo] = useState("")
  const [nuevo, setNuevo] = useState("")
  const [enviando, setEnviando] = useState(false)
  const [abierta, setAbierta] = useState<number | null>(null)
  const [configurando, setConfigurando] = useState<number | null>(null)

  const coleccion = vista === null ? null : (colecciones.find((col) => col.id === vista) ?? null)
  const deLaColeccion = useMemo(() => (vista === null ? [] : cosasDe(cosas, vista)), [cosas, vista])
  usePantalla(
    useMemo(
      () => contextoInventario(coleccion ? deLaColeccion : compras, coleccion),
      [coleccion, compras, deLaColeccion],
    ),
  )

  const recargarLista = carga.reload
  function ajustar(id: number, a: Ajuste | null) {
    setAjustes((prev) => {
      const next = new Map(prev)
      if (a) next.set(id, a)
      else next.delete(id)
      return next
    })
  }

  /** Una escritura sobre una cosa: se ve de inmediato como `mientras`; si el servidor la rechaza,
   * vuelve a como estaba. */
  async function escribir(
    c: Cosa,
    mientras: Cosa | null,
    pedir: () => Promise<Cosa | null>,
    fallo: string,
  ): Promise<boolean> {
    ajustar(c.id, { cosa: mientras, sello: Infinity })
    try {
      const real = await pedir()
      sello.current += 1
      ajustar(c.id, { cosa: real, sello: sello.current })
      recargarLista()
      return true
    } catch (e) {
      ajustar(c.id, null)
      recargarLista()
      toast.error(`${fallo}: ${mensaje(e)}`)
      return false
    }
  }

  const cambiarEstado = (c: Cosa, e: EstadoDef) =>
    void escribir(c, conEstado(c, e), () => cambiarCosa(c.id, { estado_id: e.id }), "No se pudo cambiar")

  async function comprado(c: Cosa) {
    const partida = colecciones.find((col) => col.id === c.coleccionId)?.estados[0]
    const mientras = partida ? { ...conEstado(c, partida), motivo: null } : { ...c, motivo: null }
    const ok = await escribir(c, mientras, () => marcarComprado(c.id), "No se pudo marcar")
    if (ok) toast.success("Comprado", { description: c.nombre })
  }

  const posponer = (c: Cosa) => void escribir(c, { ...c, motivo: null }, () => todaviaHay(c.id), "No se pudo guardar")

  const guardar = (c: Cosa, cambios: Cambios) => escribir(c, c, () => cambiarCosa(c.id, cambios), "No se pudo guardar")

  async function borrar(c: Cosa) {
    if (!window.confirm(`¿Borrar «${c.nombre.slice(0, 80)}» de ${c.coleccion}?`)) return
    setAbierta(null)
    await escribir(
      c,
      null,
      async () => {
        await borrarCosa(c.id)
        return null
      },
      "No se pudo borrar",
    )
  }

  async function agregar() {
    const nombres = partirNombres(nuevo)
    if (nombres.length === 0 || enviando || vista === null) return
    setEnviando(true)
    try {
      const hechas = await anotarCosas(nombres, vista)
      sello.current += 1
      const con = sello.current
      setAjustes((prev) => {
        const next = new Map(prev)
        for (const h of hechas) next.set(h.id, { cosa: h, sello: con })
        return next
      })
      recargarLista()
      setNuevo("")
      const nuevas = hechas.filter((h) => h.nueva).length
      if (nuevas === 0) toast.info(hechas.length === 1 ? "Ya estaba anotado" : "Ya estaban anotadas")
      else toast.success(nuevas === 1 ? "Anotado" : `${nuevas} cosas anotadas`)
    } catch (e) {
      toast.error(`No se pudo anotar: ${mensaje(e)}`)
    } finally {
      setEnviando(false)
    }
  }

  /** Crea la colección, en blanco, y abre su hoja para ponerle lo suyo (o dejarla así). */
  async function crear() {
    const nombre = nombreNuevo.replace(/\s+/g, " ").trim()
    if (!nombre || enviando) return
    setEnviando(true)
    try {
      const col = await crearColeccion(nombre)
      sello.current += 1
      recargarLista()
      setNombreNuevo("")
      setCreando(false)
      setVista(col.id)
      setConfigurando(col.id)
    } catch (e) {
      toast.error(`No se pudo crear: ${mensaje(e)}`)
    } finally {
      setEnviando(false)
    }
  }

  async function guardarColeccion(col: Coleccion, cambios: CambiosColeccion): Promise<boolean> {
    try {
      await cambiarColeccion(col.id, cambios)
      sello.current += 1
      recargarLista()
      return true
    } catch (e) {
      toast.error(`No se pudo guardar: ${mensaje(e)}`)
      return false
    }
  }

  async function quitarColeccion(col: Coleccion) {
    const n = cosas.filter((c) => c.coleccionId === col.id).length
    const conQue = n === 0 ? "" : n === 1 ? " y la cosa que tiene" : ` y sus ${n} cosas`
    if (!window.confirm(`¿Borrar la colección «${col.nombre.slice(0, 60)}»${conQue}?`)) return
    try {
      await borrarColeccion(col.id)
      sello.current += 1
      setConfigurando(null)
      setVista(null)
      recargarLista()
    } catch (e) {
      toast.error(`No se pudo borrar: ${mensaje(e)}`)
    }
  }

  const cosaAbierta = abierta == null ? null : (cosas.find((c) => c.id === abierta) ?? null)
  const enHoja = configurando == null ? null : (colecciones.find((col) => col.id === configurando) ?? null)
  const cuantasDe = (id: number) => cosas.filter((c) => c.coleccionId === id).length

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <div>
        <h1 className="text-[28px] leading-tight font-black tracking-tight">Colecciones</h1>
        <p className="mt-1 text-[15px] font-medium text-c-tenue">
          Lo que quieras llevar anotado: cada colección con sus propios estados y campos.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Qué ver">
        {hayCompras ? (
          <Chip activo={vista === null} onClick={() => setVista("comprar")} cuenta={compras.length}>
            Por comprar
          </Chip>
        ) : null}
        {colecciones.map((col) => (
          <Chip key={col.id} activo={vista === col.id} onClick={() => setVista(col.id)} cuenta={cuantasDe(col.id)}>
            {col.nombre}
          </Chip>
        ))}
        {creando ? (
          <form
            className="flex items-center gap-2"
            onSubmit={(ev) => {
              ev.preventDefault()
              void crear()
            }}
          >
            <input
              autoFocus
              className={cn(campo, "h-10 w-40 text-[15px]")}
              placeholder="Libros, cocina…"
              aria-label="Nombre de la colección nueva"
              value={nombreNuevo}
              onChange={(e) => setNombreNuevo(e.target.value)}
              onBlur={() => (nombreNuevo.trim() ? null : setCreando(false))}
              maxLength={80}
              enterKeyHint="done"
            />
            <button
              type="submit"
              disabled={!nombreNuevo.trim() || enviando}
              className="c-boton h-10 bg-c-sup px-3 text-[15px] font-extrabold disabled:opacity-40"
            >
              Crear
            </button>
          </form>
        ) : (
          <button
            type="button"
            onClick={() => setCreando(true)}
            className="inline-flex h-10 items-center gap-1 rounded-full border-2 border-dashed border-c-borde px-3.5 text-[15px] font-bold hover:bg-c-suave"
          >
            <Plus className="size-4" strokeWidth={3} />
            Colección
          </button>
        )}
      </div>

      {coleccion ? (
        <div className="space-y-2.5">
          <form
            className="flex gap-2"
            onSubmit={(ev) => {
              ev.preventDefault()
              void agregar()
            }}
          >
            <input
              className={campo}
              placeholder={`Agregar a ${coleccion.nombre}`}
              aria-label={`Cosas para anotar en ${coleccion.nombre}`}
              value={nuevo}
              onChange={(e) => setNuevo(e.target.value)}
              maxLength={2000}
              enterKeyHint="done"
            />
            <button
              type="submit"
              disabled={partirNombres(nuevo).length === 0 || enviando}
              className="c-boton shrink-0 bg-c-amarillo px-4 text-[16px] font-black text-c-sobre disabled:opacity-40"
            >
              {enviando ? "…" : "Anotar"}
            </button>
          </form>
          <button
            type="button"
            onClick={() => setConfigurando(coleccion.id)}
            className="inline-flex items-center gap-1.5 text-[14px] font-bold underline decoration-2 underline-offset-4 hover:decoration-c-azul"
          >
            <Settings2 className="size-4" aria-hidden />
            Estados y campos de {coleccion.nombre}
          </button>
        </div>
      ) : null}

      {carga.loading && !carga.data ? (
        <Cargando />
      ) : carga.error && !carga.data ? (
        <ErrorCarga mensaje={carga.error} reintentar={carga.reload} />
      ) : !coleccion ? (
        compras.length > 0 ? (
          <Lista>
            {compras.map((c) => (
              <FilaCompra
                key={c.id}
                c={c}
                campos={colecciones.find((col) => col.id === c.coleccionId)?.campos ?? []}
                hoy={hoy}
                onAbrir={(x) => setAbierta(x.id)}
                onComprado={(x) => void comprado(x)}
                onTodaviaHay={posponer}
              />
            ))}
          </Lista>
        ) : (
          <Vacio>
            {colecciones.length === 0
              ? "Todavía no hay colecciones. Crea la primera con «+ Colección»: los libros que leíste, lo que hay en la cocina, lo que quieras llevar. Empieza en blanco y le pones los estados y campos que te sirvan."
              : "No hay nada por comprar. Cuando una cosa pase a un estado que manda a comprar, aparece acá."}
          </Vacio>
        )
      ) : deLaColeccion.length > 0 ? (
        <Lista>
          {deLaColeccion.map((c) => (
            <FilaCosa
              key={c.id}
              c={c}
              estados={coleccion.estados}
              campos={coleccion.campos}
              hoy={hoy}
              onAbrir={(x) => setAbierta(x.id)}
              onEstado={cambiarEstado}
            />
          ))}
        </Lista>
      ) : (
        <Vacio>
          Escribe arriba lo que va en {coleccion.nombre}. Puedes anotar varias cosas de una vez, separadas por coma.
        </Vacio>
      )}

      <FichaCosa
        cosa={cosaAbierta}
        colecciones={colecciones}
        onCerrar={() => setAbierta(null)}
        onEstado={cambiarEstado}
        onGuardar={guardar}
        onBorrar={(c) => void borrar(c)}
      />
      <HojaColeccion
        coleccion={enHoja}
        cuantas={enHoja ? cuantasDe(enHoja.id) : 0}
        onCerrar={() => setConfigurando(null)}
        onGuardar={guardarColeccion}
        onBorrar={(col) => void quitarColeccion(col)}
      />
    </div>
  )
}
