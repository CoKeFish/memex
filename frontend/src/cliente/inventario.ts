// «Colecciones»: colecciones de cosas para lo que se quiera llevar (la cocina y lo que toca
// comprar, los libros leídos, las películas vistas). Lo general son la colección, la cosa y el
// estado. Una colección nace en blanco y lo específico lo define cada una: sus estados (opcionales,
// en orden; de cada uno se sabe si manda la cosa a la lista de compras) y sus campos (los datos
// propios de sus cosas: talla, autor). Lleva compras la que tiene algún estado que manda a comprar.
// El servidor dice por qué toca comprar algo (`motivo`); acá se pide, se cambia, se agrupa y se
// pone en palabras.
import { apiDelete, apiGet, apiPatch, apiPost } from "@/lib/api"
import { diasEntre, fechaCorta } from "./dias"

/** Un estado de una colección. */
export interface EstadoDef {
  id: number
  nombre: string
  /** Una cosa en este estado va a la lista de compras. */
  comprar: boolean
}

export type TipoCampo = "texto" | "fecha"

/** Un campo de una colección: un dato propio de sus cosas. El de fecha se guarda `YYYY-MM-DD`. */
export interface CampoDef {
  nombre: string
  tipo: TipoCampo
}

export interface Coleccion {
  id: number
  nombre: string
  /** En orden; el primero es el de partida (cosa recién anotada o recién comprada). Puede no
   * tener ninguno: entonces es una lista y sus cosas no tienen estado. */
  estados: EstadoDef[]
  /** Los datos propios de las cosas de esta colección. */
  campos: CampoDef[]
  /** Lleva compras: alguno de sus estados manda a la lista de compras. Solo entonces sus cosas
   * tienen cantidad, punto de aviso, duración y «ya lo compré». */
  compras: boolean
}

/** Por qué una cosa está en la lista de compras: su estado lo pide, la cuenta bajó al punto de
 * aviso, o por su duración ya debe estar acabándose. */
export type Motivo = "estado" | "cantidad" | "por_acabarse"

export interface Cosa {
  id: number
  nombre: string
  coleccionId: number
  coleccion: string
  /** Sin estado si su colección no tiene estados (o se quitó el que tenía). */
  estadoId: number | null
  estado: string | null
  /** El estado en que está pide comprar. */
  comprar: boolean
  cantidad: number | null
  unidad: string
  /** Con esta cantidad o menos, toca comprar. */
  minimo: number | null
  /** Cuánto dura según la persona; `dura` es eso o lo que muestran sus compras. */
  duraDias: number | null
  dura: number | null
  duraOrigen: "declarada" | "estimada" | null
  /** `YYYY-MM-DD`: cuándo se acabaría según la última compra y cuánto dura. */
  seAcaba: string | null
  motivo: Motivo | null
  /** Cuándo se compró por última vez (instante ISO). */
  repuesto: string | null
  /** Los datos de los campos de su colección. */
  detalle: Record<string, string>
  nota: string
}

export interface Inventario {
  colecciones: Coleccion[]
  cosas: Cosa[]
}

interface CosaApi {
  id: number
  nombre: string
  coleccion_id: number
  coleccion: string
  estado_id: number | null
  estado: string | null
  comprar: boolean
  cantidad: number | null
  unidad: string
  minimo: number | null
  dura_dias: number | null
  dura: number | null
  dura_origen: "declarada" | "estimada" | null
  se_acaba: string | null
  motivo: Motivo | null
  repuesto_at: string | null
  detalle: Record<string, string>
  nota: string
}

function aCosa(f: CosaApi): Cosa {
  return {
    id: f.id,
    nombre: f.nombre,
    coleccionId: f.coleccion_id,
    coleccion: f.coleccion,
    estadoId: f.estado_id,
    estado: f.estado,
    comprar: f.comprar,
    cantidad: f.cantidad,
    unidad: f.unidad,
    minimo: f.minimo,
    duraDias: f.dura_dias,
    dura: f.dura,
    duraOrigen: f.dura_origen,
    seAcaba: f.se_acaba,
    motivo: f.motivo,
    repuesto: f.repuesto_at,
    detalle: f.detalle ?? {},
    nota: f.nota,
  }
}

export async function fetchInventario(): Promise<Inventario> {
  const r = await apiGet<{ colecciones: Coleccion[]; cosas: CosaApi[] }>("/inventario")
  return { colecciones: r.colecciones, cosas: r.cosas.map(aCosa) }
}

// ---- Colecciones ----------------------------------------------------------------------------

/** Un estado como se manda al guardar: con su número si ya existía, sin número si es nuevo. */
export interface EstadoDado {
  id?: number
  nombre: string
  comprar: boolean
}

export interface CambiosColeccion {
  nombre?: string
  /** La lista completa, en orden. */
  estados?: EstadoDado[]
  /** La lista completa. El tipo de un campo que ya existe no se cambia. */
  campos?: CampoDef[]
}

/** Crea una colección. Nace en blanco: sin estados ni campos. */
export async function crearColeccion(nombre: string): Promise<Coleccion> {
  return apiPost<Coleccion>("/inventario/colecciones", { nombre })
}

export async function cambiarColeccion(id: number, cambios: CambiosColeccion): Promise<Coleccion> {
  return apiPatch<Coleccion>(`/inventario/colecciones/${id}`, cambios)
}

/** Borra la colección con todas sus cosas. */
export async function borrarColeccion(id: number): Promise<void> {
  await apiDelete(`/inventario/colecciones/${id}`)
}

/** Lo que impide guardar los estados de una colección, o null si están bien. */
export function errorDeEstados(estados: EstadoDado[]): string | null {
  const nombres = estados.map((e) => e.nombre.replace(/\s+/g, " ").trim())
  if (nombres.some((n) => !n)) return "Hay un estado sin nombre"
  const vistos = new Set(nombres.map((n) => n.toLocaleLowerCase("es")))
  if (vistos.size !== nombres.length) return "Hay dos estados con el mismo nombre"
  if (estados.length > 0 && estados[0].comprar) {
    return `El primer estado («${nombres[0]}») es el de partida, donde queda lo recién comprado: no puede mandar a la lista de compras`
  }
  return null
}

// ---- Cosas ------------------------------------------------------------------------------------

export interface Anotada extends Cosa {
  /** false = ya estaba anotada y se actualizó. */
  nueva: boolean
}

/** Anota una o varias cosas en una colección, en su estado de partida. */
export async function anotarCosas(nombres: string[], coleccionId: number): Promise<Anotada[]> {
  const r = await apiPost<(CosaApi & { nueva: boolean })[]>("/inventario", { nombres, coleccion_id: coleccionId })
  return r.map((f) => ({ ...aCosa(f), nueva: f.nueva }))
}

/** Lo que se puede cambiar de una cosa. `null` en cantidad, mínimo o duración = dejar de llevarlo;
 * en `detalle`, un valor vacío quita ese dato. */
export interface Cambios {
  nombre?: string
  coleccion_id?: number
  estado_id?: number
  cantidad?: number | null
  unidad?: string
  minimo?: number | null
  dura_dias?: number | null
  detalle?: Record<string, string>
  nota?: string
}

export async function cambiarCosa(id: number, cambios: Cambios): Promise<Cosa> {
  return aCosa(await apiPatch<CosaApi>(`/inventario/${id}`, cambios))
}

export async function marcarComprado(id: number): Promise<Cosa> {
  return aCosa(await apiPost<CosaApi>(`/inventario/${id}/comprado`))
}

/** «Todavía hay»: deja de sugerir por unos días algo que por duración ya debía acabarse. */
export async function todaviaHay(id: number): Promise<Cosa> {
  return aCosa(await apiPost<CosaApi>(`/inventario/${id}/posponer`))
}

export async function borrarCosa(id: number): Promise<void> {
  await apiDelete(`/inventario/${id}`)
}

// ---- Agrupar --------------------------------------------------------------------------------

const ORDEN_MOTIVO: Record<Motivo, number> = { estado: 0, cantidad: 1, por_acabarse: 2 }

function porNombre(a: string, b: string): number {
  return a.localeCompare(b, "es", { sensitivity: "base" })
}

/** La lista de compras: primero lo que su estado pide comprar (los estados más avanzados de cada
 * colección antes), después lo que bajó al punto de aviso, después lo que está por acabarse (lo
 * más próximo antes); dentro de cada grupo, por nombre. */
export function listaDeCompras(cosas: Cosa[], colecciones: Coleccion[]): Cosa[] {
  const puesto = new Map<number, number>()
  for (const col of colecciones) col.estados.forEach((e, i) => puesto.set(e.id, i))
  const grupo = (c: Cosa) => (c.motivo ? ORDEN_MOTIVO[c.motivo] : 9)
  return cosas
    .filter((c) => c.motivo != null)
    .sort((a, b) => {
      if (grupo(a) !== grupo(b)) return grupo(a) - grupo(b)
      if (a.motivo === "estado") {
        const avance = (puesto.get(b.estadoId ?? -1) ?? 0) - (puesto.get(a.estadoId ?? -1) ?? 0)
        if (avance !== 0) return avance
      }
      if (a.motivo === "por_acabarse" && a.seAcaba !== b.seAcaba) {
        return (a.seAcaba ?? "").localeCompare(b.seAcaba ?? "")
      }
      return porNombre(a.nombre, b.nombre)
    })
}

/** Las cosas de una colección, por nombre. */
export function cosasDe(cosas: Cosa[], coleccionId: number): Cosa[] {
  return cosas.filter((c) => c.coleccionId === coleccionId).sort((a, b) => porNombre(a.nombre, b.nombre))
}

/** Cómo queda una cosa al tocarle el estado, mientras el servidor contesta. */
export function conEstado(c: Cosa, e: EstadoDef): Cosa {
  const porCuenta = c.cantidad != null && c.cantidad <= (c.minimo ?? 0)
  return {
    ...c,
    estadoId: e.id,
    estado: e.nombre,
    comprar: e.comprar,
    motivo: e.comprar ? "estado" : porCuenta ? "cantidad" : null,
  }
}

// ---- Lo que cambió acá y el servidor todavía no devolvió ------------------------------------

/** Un cambio hecho en esta pantalla: cómo queda la cosa (null = borrada) y su sello, el número de
 * escrituras terminadas cuando el servidor lo confirmó (`Infinity` mientras no contesta). */
export interface Ajuste {
  cosa: Cosa | null
  sello: number
}

/** Lo que trajo el servidor con los cambios de esta pantalla encima. Una carga pedida cuando ya
 * iban `selloCarga` escrituras terminadas incluye esos cambios: solo se aplican los posteriores.
 * Así una carga que venía en camino no deshace por un instante lo que se acaba de tocar. */
export function conAjustes(cosas: Cosa[], ajustes: ReadonlyMap<number, Ajuste>, selloCarga: number): Cosa[] {
  const vivos = new Map([...ajustes].filter(([, a]) => a.sello > selloCarga))
  if (vivos.size === 0) return cosas
  const out: Cosa[] = []
  for (const c of cosas) {
    const a = vivos.get(c.id)
    if (!a) out.push(c)
    else if (a.cosa) out.push(a.cosa)
    vivos.delete(c.id)
  }
  // Lo recién anotado, que la carga todavía no trae.
  for (const a of vivos.values()) if (a.cosa) out.push(a.cosa)
  return out
}

// ---- En palabras ----------------------------------------------------------------------------

/** «arroz, pasta; aceite» o una por renglón → cada cosa por separado, sin vacías ni repetidas. */
export function partirNombres(texto: string): string[] {
  const vistos = new Set<string>()
  const out: string[] = []
  for (const parte of texto.split(/[,;\n]+/)) {
    const nombre = parte.replace(/\s+/g, " ").trim()
    const k = nombre.toLocaleLowerCase("es")
    if (nombre && !vistos.has(k)) {
      vistos.add(k)
      out.push(nombre)
    }
  }
  return out
}

/** Un número sin ceros de sobra: 2 → «2», 1.5 → «1,5». */
export function numero(n: number): string {
  return String(Math.round(n * 100) / 100).replace(".", ",")
}

/** Lo escrito en un campo de número («1,5», «2»): el número, null si está vacío, NaN si no es uno. */
export function leerNumero(texto: string): number | null {
  const t = texto.trim().replace(",", ".")
  if (!t) return null
  return /^\d+(\.\d+)?$/.test(t) ? Number(t) : Number.NaN
}

function cuanto(c: Pick<Cosa, "cantidad" | "unidad">): string {
  return c.cantidad == null ? "" : `${numero(c.cantidad)}${c.unidad ? ` ${c.unidad}` : ""}`
}

/** `firme` = lo dijo la persona o la cuenta; `estimado` = se deduce de cuánto dura. */
export type TonoMotivo = "firme" | "estimado"

/** Por qué algo está en la lista de compras, para la pastilla de la fila. */
export function porQue(
  c: Pick<Cosa, "motivo" | "estado" | "cantidad" | "unidad" | "seAcaba">,
  hoy: string,
): { texto: string; tono: TonoMotivo } | null {
  if (c.motivo === "estado") return { texto: c.estado ?? "", tono: "firme" }
  if (c.motivo === "cantidad") {
    const verbo = c.cantidad === 1 ? "Queda" : "Quedan"
    return { texto: c.cantidad === 0 ? "No queda" : `${verbo} ${cuanto(c)}`, tono: "firme" }
  }
  if (c.motivo !== "por_acabarse" || !c.seAcaba) return null
  const n = diasEntre(hoy, c.seAcaba)
  if (n < 0) return { texto: "Ya debió acabarse", tono: "estimado" }
  if (n === 0) return { texto: "Se acabaría hoy", tono: "estimado" }
  if (n === 1) return { texto: "Se acabaría mañana", tono: "estimado" }
  return { texto: `Se acabaría en ${n} días`, tono: "estimado" }
}

/** Una fecha `YYYY-MM-DD` para leer: «2 nov», con el año si no es el actual. */
export function fechaLegible(iso: string, hoy: string): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso
  return iso.slice(0, 4) === hoy.slice(0, 4) ? fechaCorta(iso) : `${fechaCorta(iso)} ${iso.slice(0, 4)}`
}

/** Lo que se sabe de una cosa en una línea: «2 kg · talla: M · dura unos 30 días». Con los campos
 * de su colección, los de fecha se leen como fecha («leído el: 2 nov»). */
export function resumen(
  c: Pick<Cosa, "cantidad" | "unidad" | "detalle" | "dura" | "nota">,
  campos: CampoDef[] = [],
  hoy = "",
): string {
  const fechas = new Set(campos.filter((x) => x.tipo === "fecha").map((x) => x.nombre))
  const partes: string[] = []
  if (c.cantidad != null) partes.push(cuanto(c))
  for (const [k, v] of Object.entries(c.detalle)) partes.push(`${k}: ${fechas.has(k) ? fechaLegible(v, hoy) : v}`)
  if (c.dura) partes.push(c.dura === 1 ? "dura un día" : `dura unos ${c.dura} días`)
  if (c.nota) partes.push(c.nota)
  return partes.join(" · ")
}

const MAX_LINEAS = 80

/** Lo que el asistente necesita saber de la pantalla para actuar sobre ella: las cosas que se ven,
 * con su número (el `--id` de `memex inventario`), su colección y su estado; y, parado en una
 * colección, los estados y campos que esa colección acepta. */
export function contextoInventario(cosas: Cosa[], coleccion: Coleccion | null): string {
  const donde = coleccion ? `la colección «${coleccion.nombre}»` : "la lista de compras"
  const lineas = [`las colecciones (memex inventario), en ${donde}.`]
  if (coleccion) {
    const estados = coleccion.estados.map((e) => (e.comprar ? `${e.nombre} (manda a comprar)` : e.nombre))
    lineas.push(
      estados.length > 0 ? `Estados de esta colección: ${estados.join(", ")}.` : "Esta colección no tiene estados.",
    )
    const campos = coleccion.campos.map((c) => (c.tipo === "fecha" ? `${c.nombre} (fecha, AAAA-MM-DD)` : c.nombre))
    if (campos.length > 0) lineas.push(`Campos de esta colección: ${campos.join(", ")}.`)
  }
  lineas.push(cosas.length > 0 ? "Cosas que se ven:" : "No hay cosas a la vista.")
  for (const c of cosas.slice(0, MAX_LINEAS)) {
    const estado = c.estado ? `: ${c.estado}` : ""
    lineas.push(`- «${c.nombre}» (cosa ${c.id}, colección ${c.coleccion})${estado}`)
  }
  return lineas.join("\n")
}
