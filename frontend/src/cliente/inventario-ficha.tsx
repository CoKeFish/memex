// La ficha de una cosa. Arriba, su estado, si su colección tiene estados: se cambia al tocarlo.
// Debajo, lo que se guarda con «Guardar»: nombre, colección, los campos propios de su colección
// (talla, autor…) y la nota. La cuenta (cuánto hay, con cuánto toca comprar, cuánto dura) solo
// aparece si la colección lleva compras.
import { useState, type ChangeEvent, type ReactNode } from "react"
import { Trash2 } from "lucide-react"
import { toast } from "sonner"
import { cn } from "@/lib/utils"
import { hoyIso, nombreDia, zonaActual } from "./dias"
import { leerNumero, numero, type Cambios, type Coleccion, type Cosa, type EstadoDef } from "./inventario"
import { Hoja } from "./menu"

const campo =
  "h-12 w-full min-w-0 rounded-[6px] border-[2.5px] border-c-borde bg-c-sup px-3 text-[17px] font-medium outline-none focus-visible:shadow-[3px_3px_0_var(--c-azul)]"

export function Campo({ titulo, ayuda, children }: { titulo: string; ayuda?: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <label className="block space-y-1.5">
        <span className="block text-[14px] font-extrabold">{titulo}</span>
        {children}
      </label>
      {ayuda ? <p className="text-[13px] font-medium text-c-tenue">{ayuda}</p> : null}
    </div>
  )
}

/** Los estados de la colección, uno marcado. Amarillo = ese estado manda a la lista de compras. */
function Estados({
  estados,
  actual,
  nombre,
  onCambio,
}: {
  estados: EstadoDef[]
  actual: number | null
  nombre: string
  onCambio: (e: EstadoDef) => void
}) {
  return (
    <div role="radiogroup" aria-label={`Estado de ${nombre}`} className="flex flex-wrap gap-2">
      {estados.map((e) => (
        <button
          key={e.id}
          type="button"
          role="radio"
          aria-checked={actual === e.id}
          onClick={() => (actual === e.id ? null : onCambio(e))}
          className={cn(
            "h-11 min-w-[5.5rem] grow rounded-[6px] border-2 border-c-borde px-3 text-[15px] font-extrabold whitespace-nowrap transition-colors",
            actual !== e.id
              ? "bg-c-sup text-c-tenue hover:bg-c-suave"
              : e.comprar
                ? "bg-c-amarillo text-c-sobre"
                : "bg-c-tinta text-c-sup",
          )}
        >
          {e.nombre}
        </button>
      ))}
    </div>
  )
}

interface Formulario {
  nombre: string
  coleccionId: number
  cantidad: string
  unidad: string
  minimo: string
  dura: string
  nota: string
}

/** Lo que cambió en el formulario respecto de la cosa; un texto si algo no se puede guardar. */
function cambiosDe(c: Cosa, f: Formulario, datos: Record<string, string>): Cambios | string {
  const cambios: Cambios = {}
  const nombre = f.nombre.replace(/\s+/g, " ").trim()
  if (!nombre) return "Falta el nombre"
  if (nombre !== c.nombre) cambios.nombre = nombre
  const cantidad = leerNumero(f.cantidad)
  if (Number.isNaN(cantidad)) return "La cantidad va en números"
  if (cantidad !== c.cantidad) cambios.cantidad = cantidad
  if (f.unidad.trim() !== c.unidad) cambios.unidad = f.unidad.trim()
  const minimo = leerNumero(f.minimo)
  if (Number.isNaN(minimo)) return "«Comprar cuando queden» va en números"
  if (minimo !== c.minimo) cambios.minimo = minimo
  const dura = leerNumero(f.dura)
  if (dura != null && (!Number.isInteger(dura) || dura < 1)) return "La duración va en días enteros"
  if (dura !== c.duraDias) cambios.dura_dias = dura
  if (f.nota.trim() !== c.nota) cambios.nota = f.nota.trim()
  if (f.coleccionId !== c.coleccionId) {
    // Al pasarla a otra colección solo viajan los campos que las dos tienen: eso lo decide el
    // servidor, así que los datos de los campos de la anterior no se mandan.
    cambios.coleccion_id = f.coleccionId
    return cambios
  }
  const detalle: Record<string, string> = {}
  for (const [k, v] of Object.entries(datos)) {
    if (v.trim() !== (c.detalle[k] ?? "")) detalle[k] = v.trim()
  }
  if (Object.keys(detalle).length > 0) cambios.detalle = detalle
  return cambios
}

function Contenido({
  c,
  coleccion,
  colecciones,
  onEstado,
  onGuardar,
  onBorrar,
  onCerrar,
}: {
  c: Cosa
  coleccion: Coleccion
  colecciones: Coleccion[]
  onEstado: (c: Cosa, e: EstadoDef) => void
  onGuardar: (c: Cosa, cambios: Cambios) => Promise<boolean>
  onBorrar: (c: Cosa) => void
  onCerrar: () => void
}) {
  const [f, setF] = useState<Formulario>({
    nombre: c.nombre,
    coleccionId: c.coleccionId,
    cantidad: c.cantidad == null ? "" : numero(c.cantidad),
    unidad: c.unidad,
    minimo: c.minimo == null ? "" : numero(c.minimo),
    dura: c.duraDias == null ? "" : String(c.duraDias),
    nota: c.nota,
  })
  const [datos, setDatos] = useState<Record<string, string>>(() =>
    Object.fromEntries(coleccion.campos.map((k) => [k.nombre, c.detalle[k.nombre] ?? ""])),
  )
  const [enviando, setEnviando] = useState(false)
  const poner = (k: Exclude<keyof Formulario, "coleccionId">) => (ev: ChangeEvent<HTMLInputElement>) =>
    setF((prev) => ({ ...prev, [k]: ev.target.value }))
  const seMuda = f.coleccionId !== c.coleccionId

  async function guardar() {
    const cambios = cambiosDe(c, f, datos)
    if (typeof cambios === "string") {
      toast.error(cambios)
      return
    }
    if (Object.keys(cambios).length === 0) {
      onCerrar()
      return
    }
    setEnviando(true)
    const ok = await onGuardar(c, cambios)
    setEnviando(false)
    if (ok) onCerrar()
  }

  const ultima = c.repuesto ? nombreDia(hoyIso(new Date(c.repuesto), zonaActual()), hoyIso()).toLowerCase() : null

  return (
    <form
      className="space-y-5 px-4"
      onSubmit={(ev) => {
        ev.preventDefault()
        void guardar()
      }}
    >
      {coleccion.estados.length > 0 ? (
        <div className="space-y-1.5">
          <Estados estados={coleccion.estados} actual={c.estadoId} nombre={c.nombre} onCambio={(e) => onEstado(c, e)} />
          {coleccion.compras && ultima ? (
            <p className="text-[13px] font-medium text-c-tenue">Última compra: {ultima}.</p>
          ) : null}
        </div>
      ) : null}

      <Campo titulo="Nombre">
        <input className={campo} value={f.nombre} onChange={poner("nombre")} maxLength={200} />
      </Campo>
      <Campo
        titulo="Colección"
        ayuda={
          seMuda
            ? "Al pasarla conserva el estado si allá hay uno que se llame igual, y los campos que las dos tengan."
            : undefined
        }
      >
        <select
          className={campo}
          value={f.coleccionId}
          onChange={(ev) => setF((prev) => ({ ...prev, coleccionId: Number(ev.target.value) }))}
        >
          {colecciones.map((col) => (
            <option key={col.id} value={col.id}>
              {col.nombre}
            </option>
          ))}
        </select>
      </Campo>

      {seMuda ? null : coleccion.campos.length > 0 ? (
        coleccion.campos.map((k) => (
          <Campo key={k.nombre} titulo={k.nombre.charAt(0).toUpperCase() + k.nombre.slice(1)}>
            <input
              className={campo}
              type={k.tipo === "fecha" ? "date" : "text"}
              value={datos[k.nombre] ?? ""}
              onChange={(ev) => setDatos((prev) => ({ ...prev, [k.nombre]: ev.target.value }))}
              maxLength={k.tipo === "fecha" ? undefined : 200}
            />
          </Campo>
        ))
      ) : (
        <p className="text-[13px] font-medium text-c-tenue">
          {coleccion.nombre} no tiene campos propios (autor, talla, fecha…). Se agregan en «Estados y campos» de la
          colección.
        </p>
      )}

      {coleccion.compras ? (
        <>
          <div className="grid grid-cols-2 gap-3">
            <Campo titulo="Cuánto hay">
              <input
                className={campo}
                value={f.cantidad}
                onChange={poner("cantidad")}
                inputMode="decimal"
                placeholder="Sin contar"
              />
            </Campo>
            <Campo titulo="Unidad">
              <input
                className={campo}
                value={f.unidad}
                onChange={poner("unidad")}
                placeholder="kg, pares…"
                maxLength={40}
              />
            </Campo>
          </div>
          <Campo titulo="Comprar cuando queden" ayuda="Con esa cantidad o menos, entra sola a la lista de compras.">
            <input
              className={campo}
              value={f.minimo}
              onChange={poner("minimo")}
              inputMode="decimal"
              placeholder="Sin aviso"
            />
          </Campo>
          <Campo
            titulo="Cuántos días dura"
            ayuda={
              c.duraOrigen === "estimada" && c.dura
                ? `Según tus compras, unos ${c.dura} días. Si escribes otro número, vale el tuyo.`
                : "Pasado ese tiempo desde la última compra, entra a la lista. Vacío: se calcula de tus compras."
            }
          >
            <input
              className={campo}
              value={f.dura}
              onChange={poner("dura")}
              inputMode="numeric"
              placeholder={c.duraOrigen === "estimada" && c.dura ? `${c.dura} (calculado)` : "Sin dato"}
            />
          </Campo>
        </>
      ) : null}
      <Campo titulo="Nota">
        <input className={campo} value={f.nota} onChange={poner("nota")} maxLength={2000} />
      </Campo>

      <div className="flex items-center gap-3 pt-1">
        <button
          type="submit"
          disabled={enviando}
          className="c-boton h-12 flex-1 bg-c-azul text-[17px] font-extrabold text-c-sobre disabled:opacity-50"
        >
          {enviando ? "Guardando…" : "Guardar"}
        </button>
        <button
          type="button"
          onClick={() => onBorrar(c)}
          aria-label={`Borrar ${c.nombre}`}
          className="c-boton flex size-12 shrink-0 items-center justify-center bg-c-sup"
        >
          <Trash2 className="size-5" />
        </button>
      </div>
    </form>
  )
}

export function FichaCosa({
  cosa,
  colecciones,
  onCerrar,
  onEstado,
  onGuardar,
  onBorrar,
}: {
  /** La cosa abierta; null = la hoja está cerrada. */
  cosa: Cosa | null
  colecciones: Coleccion[]
  onCerrar: () => void
  onEstado: (c: Cosa, e: EstadoDef) => void
  onGuardar: (c: Cosa, cambios: Cambios) => Promise<boolean>
  onBorrar: (c: Cosa) => void
}) {
  const coleccion = cosa ? (colecciones.find((col) => col.id === cosa.coleccionId) ?? null) : null
  return (
    <Hoja abierto={cosa != null} onCerrar={onCerrar} titulo={cosa?.nombre ?? "Cosa"} subtitulo={cosa?.coleccion}>
      {cosa && coleccion ? (
        <Contenido
          key={`${cosa.id}-${coleccion.id}-${coleccion.campos.map((k) => `${k.nombre}:${k.tipo}`).join("|")}`}
          c={cosa}
          coleccion={coleccion}
          colecciones={colecciones}
          onEstado={onEstado}
          onGuardar={onGuardar}
          onBorrar={onBorrar}
          onCerrar={onCerrar}
        />
      ) : null}
    </Hoja>
  )
}
