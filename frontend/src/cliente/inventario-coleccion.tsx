// La hoja de una colección: acá se define lo propio de ella, que nace en blanco. Sus estados, si
// los tiene, en orden (el primero es el de partida: donde queda una cosa recién anotada) y cuáles
// mandan la cosa a la lista de compras; y sus campos, los datos propios de sus cosas (autor, talla),
// cada uno de texto o de fecha.
import { useState } from "react"
import { ArrowUp, CalendarDays, Plus, ShoppingBasket, Trash2, X } from "lucide-react"
import { toast } from "sonner"
import { cn } from "@/lib/utils"
import {
  errorDeEstados,
  type CambiosColeccion,
  type CampoDef,
  type Coleccion,
  type EstadoDado,
  type TipoCampo,
} from "./inventario"
import { Campo } from "./inventario-ficha"
import { Hoja } from "./menu"

const campo =
  "h-12 w-full min-w-0 rounded-[6px] border-[2.5px] border-c-borde bg-c-sup px-3 text-[17px] font-medium outline-none focus-visible:shadow-[3px_3px_0_var(--c-azul)]"

/** Un estado en edición; `llave` solo sirve para que la fila no pierda el foco al reordenar. */
interface Fila extends EstadoDado {
  llave: number
}

const botonChico =
  "flex size-10 shrink-0 items-center justify-center rounded-[6px] border-2 border-transparent text-c-tenue hover:border-c-borde hover:text-c-tinta disabled:opacity-30 disabled:hover:border-transparent"

function Contenido({
  col,
  cuantas,
  onGuardar,
  onBorrar,
  onCerrar,
}: {
  col: Coleccion
  cuantas: number
  onGuardar: (col: Coleccion, cambios: CambiosColeccion) => Promise<boolean>
  onBorrar: (col: Coleccion) => void
  onCerrar: () => void
}) {
  const [nombre, setNombre] = useState(col.nombre)
  const [estados, setEstados] = useState<Fila[]>(() => col.estados.map((e, i) => ({ ...e, llave: i })))
  const [serie, setSerie] = useState(col.estados.length)
  const [campos, setCampos] = useState<CampoDef[]>(col.campos)
  const [campoNuevo, setCampoNuevo] = useState("")
  const [tipoNuevo, setTipoNuevo] = useState<TipoCampo>("texto")
  const yaEsta = (nombre: string) =>
    campos.some((c) => c.nombre.toLocaleLowerCase("es") === nombre.toLocaleLowerCase("es"))
  const [enviando, setEnviando] = useState(false)

  const cambiarEstado = (llave: number, cambio: Partial<EstadoDado>) =>
    setEstados((prev) => prev.map((e) => (e.llave === llave ? { ...e, ...cambio } : e)))
  const subir = (i: number) =>
    setEstados((prev) => {
      const next = [...prev]
      ;[next[i - 1], next[i]] = [next[i], next[i - 1]]
      return next
    })

  function agregarEstado() {
    setEstados((prev) => [...prev, { nombre: "", comprar: false, llave: serie }])
    setSerie((n) => n + 1)
  }

  function agregarCampo() {
    const limpio = campoNuevo.replace(/\s+/g, " ").trim()
    if (!limpio) return
    if (!yaEsta(limpio)) setCampos((prev) => [...prev, { nombre: limpio, tipo: tipoNuevo }])
    setCampoNuevo("")
    setTipoNuevo("texto")
  }

  async function guardar() {
    const limpioNombre = nombre.replace(/\s+/g, " ").trim()
    if (!limpioNombre) {
      toast.error("Falta el nombre de la colección")
      return
    }
    const dados: EstadoDado[] = estados.map((e) => ({
      ...(e.id != null ? { id: e.id } : {}),
      nombre: e.nombre.replace(/\s+/g, " ").trim(),
      comprar: e.comprar,
    }))
    const error = errorDeEstados(dados)
    if (error) {
      toast.error(error)
      return
    }
    // Un campo escrito y sin sumar también cuenta: se quería agregar.
    const pendiente = campoNuevo.replace(/\s+/g, " ").trim()
    const todos = pendiente && !yaEsta(pendiente) ? [...campos, { nombre: pendiente, tipo: tipoNuevo }] : campos
    setEnviando(true)
    const ok = await onGuardar(col, { nombre: limpioNombre, estados: dados, campos: todos })
    setEnviando(false)
    if (ok) onCerrar()
  }

  return (
    <form
      className="space-y-6 px-4"
      onSubmit={(ev) => {
        ev.preventDefault()
        void guardar()
      }}
    >
      <Campo titulo="Nombre">
        <input className={campo} value={nombre} onChange={(ev) => setNombre(ev.target.value)} maxLength={80} />
      </Campo>

      <div className="space-y-2.5">
        <div>
          <p className="text-[14px] font-extrabold">Estados</p>
          <p className="text-[13px] font-medium text-c-tenue">
            Opcionales: en qué puede estar una cosa de esta colección (por leer, leído; hay, falta). El primero es el de
            partida: ahí queda lo recién anotado. La canasta marca los que mandan la cosa a la lista de compras; si
            alguno la tiene, las cosas de la colección también llevan cantidad, punto de aviso y duración.
          </p>
        </div>
        {estados.map((e, i) => (
          <div key={e.llave} className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => subir(i)}
              disabled={i === 0}
              aria-label={`Subir el estado ${e.nombre || i + 1}`}
              className={botonChico}
            >
              <ArrowUp className="size-5" />
            </button>
            <input
              className={campo}
              value={e.nombre}
              onChange={(ev) => cambiarEstado(e.llave, { nombre: ev.target.value })}
              placeholder={i === 0 ? "Estado de partida" : "Nombre del estado"}
              aria-label={`Nombre del estado ${i + 1}`}
              maxLength={60}
            />
            <button
              type="button"
              onClick={() => cambiarEstado(e.llave, { comprar: !e.comprar })}
              disabled={i === 0 && !e.comprar}
              aria-pressed={e.comprar}
              aria-label={`«${e.nombre || `Estado ${i + 1}`}» manda a la lista de compras`}
              title={i === 0 ? "El estado de partida no manda a comprar" : "Manda a la lista de compras"}
              className={cn(
                "flex size-12 shrink-0 items-center justify-center rounded-[6px] border-2 border-c-borde disabled:opacity-30",
                e.comprar ? "bg-c-amarillo text-c-sobre" : "bg-c-sup text-c-tenue",
              )}
            >
              <ShoppingBasket className="size-5" strokeWidth={e.comprar ? 2.6 : 2} />
            </button>
            <button
              type="button"
              onClick={() => setEstados((prev) => prev.filter((x) => x.llave !== e.llave))}
              aria-label={`Quitar el estado ${e.nombre || i + 1}`}
              className={botonChico}
            >
              <X className="size-5" />
            </button>
          </div>
        ))}
        <button
          type="button"
          onClick={agregarEstado}
          className="inline-flex h-9 items-center gap-1.5 rounded-full border-2 border-c-borde bg-c-sup px-3 text-[14px] font-bold hover:bg-c-suave"
        >
          <Plus className="size-4" strokeWidth={3} />
          Agregar estado
        </button>
        {col.estados.some((e) => !estados.some((x) => x.id === e.id)) ? (
          <p className="text-[13px] font-bold">Al quitar un estado, las cosas que estaban en él quedan sin estado.</p>
        ) : null}
      </div>

      <div className="space-y-2.5">
        <div>
          <p className="text-[14px] font-extrabold">Campos</p>
          <p className="text-[13px] font-medium text-c-tenue">
            Los datos propios de las cosas de esta colección: autor, talla, cuándo lo leíste. Cada uno es un texto o una
            fecha, y aparece en la ficha de cada cosa.
          </p>
        </div>
        {campos.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {campos.map((c) => (
              <span
                key={c.nombre}
                className="inline-flex h-9 items-center gap-1 rounded-full border-2 border-c-borde bg-c-sup pr-1 pl-3 text-[14px] font-bold"
              >
                {c.tipo === "fecha" ? <CalendarDays className="size-4" aria-label="Fecha" /> : null}
                {c.nombre}
                <button
                  type="button"
                  onClick={() => setCampos((prev) => prev.filter((x) => x.nombre !== c.nombre))}
                  aria-label={`Quitar el campo ${c.nombre}`}
                  className="flex size-7 items-center justify-center rounded-full text-c-tenue hover:text-c-tinta"
                >
                  <X className="size-4" />
                </button>
              </span>
            ))}
          </div>
        ) : null}
        <div className="flex gap-2">
          <input
            className={campo}
            value={campoNuevo}
            onChange={(ev) => setCampoNuevo(ev.target.value)}
            onKeyDown={(ev) => {
              if (ev.key === "Enter") {
                ev.preventDefault()
                agregarCampo()
              }
            }}
            placeholder="Campo nuevo"
            aria-label="Nombre del campo nuevo"
            maxLength={40}
            enterKeyHint="done"
          />
          <button
            type="button"
            onClick={agregarCampo}
            disabled={!campoNuevo.trim()}
            className="c-boton shrink-0 bg-c-sup px-4 text-[15px] font-extrabold disabled:opacity-40"
          >
            Sumar
          </button>
        </div>
        <div className="flex items-center gap-2" role="group" aria-label="Tipo del campo nuevo">
          <span className="text-[13px] font-bold text-c-tenue">Es</span>
          {(["texto", "fecha"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setTipoNuevo(t)}
              aria-pressed={tipoNuevo === t}
              className={cn(
                "inline-flex h-9 items-center gap-1.5 rounded-full border-2 border-c-borde px-3 text-[14px] font-bold",
                tipoNuevo === t ? "bg-c-tinta text-c-sup" : "bg-c-sup hover:bg-c-suave",
              )}
            >
              {t === "fecha" ? <CalendarDays className="size-4" aria-hidden /> : null}
              {t === "fecha" ? "una fecha" : "un texto"}
            </button>
          ))}
        </div>
        {col.campos.some((c) => !campos.some((x) => x.nombre === c.nombre)) ? (
          <p className="text-[13px] font-bold">Al quitar un campo se borra ese dato de las cosas de la colección.</p>
        ) : null}
      </div>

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
          onClick={() => onBorrar(col)}
          aria-label={`Borrar la colección ${col.nombre}${cuantas ? ` con sus ${cuantas} cosas` : ""}`}
          className="c-boton flex size-12 shrink-0 items-center justify-center bg-c-sup"
        >
          <Trash2 className="size-5" />
        </button>
      </div>
    </form>
  )
}

export function HojaColeccion({
  coleccion,
  cuantas,
  onCerrar,
  onGuardar,
  onBorrar,
}: {
  /** La colección abierta; null = la hoja está cerrada. */
  coleccion: Coleccion | null
  /** Cuántas cosas tiene (para avisar al borrarla). */
  cuantas: number
  onCerrar: () => void
  onGuardar: (col: Coleccion, cambios: CambiosColeccion) => Promise<boolean>
  onBorrar: (col: Coleccion) => void
}) {
  return (
    <Hoja
      abierto={coleccion != null}
      onCerrar={onCerrar}
      titulo={coleccion?.nombre ?? "Colección"}
      subtitulo="Estados y campos de esta colección"
    >
      {coleccion ? (
        <Contenido
          key={coleccion.id}
          col={coleccion}
          cuantas={cuantas}
          onGuardar={onGuardar}
          onBorrar={onBorrar}
          onCerrar={onCerrar}
        />
      ) : null}
    </Hoja>
  )
}
