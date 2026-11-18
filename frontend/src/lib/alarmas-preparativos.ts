// Qué avisos salen de los preparativos (lógica pura): uno por hora de aviso, con la lista de todo lo
// que hay que preparar a esa hora y los atajos para ir (pedir el carro, ver la ruta). Si a las 21:00
// tocan «cargar la tablet» y «llevar la cédula», sale una sola ventana con las dos cosas; «Listo»
// las marca listas a las dos.
import { enlaceUber } from "@/cliente/uber"
import type { Preparativo } from "./preparativos"

export const GRUPO_PREPARATIVOS = "preparativos"
const PREFIJO = "prep:"
/** Con más de esto en la misma hora los atajos de viaje ocupan demasiado: solo los primeros. */
const MAX_DESTINOS = 2

export interface AccionAviso {
  texto: string
  /** Enlace externo (Uber, Maps) o ruta de la app («/app/…»). */
  url: string
}

export interface AvisoPreparativos {
  id: string
  at: number
  titulo: string
  cuerpo: string
  items: string[]
  acciones: AccionAviso[]
  link: string
}

function enlaceRuta(d: NonNullable<Preparativo["para"]["destino"]>): string {
  return `https://www.google.com/maps/dir/?api=1&destination=${d.lat},${d.lng}&travelmode=driving`
}

function cuando(p: Preparativo): string {
  return p.para.hora ? `${p.para.dia === p.avisarEn.slice(0, 10) ? "hoy" : "mañana"} a las ${p.para.hora}` : ""
}

export function avisosDePreparativos(items: Preparativo[], ahoraMs: number): AvisoPreparativos[] {
  const porHora = new Map<string, Preparativo[]>()
  for (const p of items) {
    if (p.estado !== "pendiente" || Date.parse(p.avisarEn) <= ahoraMs) continue
    porHora.set(p.avisarEn, [...(porHora.get(p.avisarEn) ?? []), p])
  }
  return [...porHora.entries()]
    .sort(([a], [b]) => Date.parse(a) - Date.parse(b))
    .map(([avisarEn, ps]) => {
      const paras = [...new Map(ps.map((p) => [`${p.para.tipo}:${p.para.id}`, p])).values()]
      const uno = paras.length === 1 ? paras[0] : null
      const acciones: AccionAviso[] = []
      for (const p of paras.filter((x) => x.para.destino).slice(0, MAX_DESTINOS)) {
        const d = p.para.destino!
        acciones.push({ texto: `Pedir Uber a ${d.nombre}`, url: enlaceUber(d) })
        acciones.push({ texto: paras.length === 1 ? "Ver la ruta" : `Ver la ruta a ${d.nombre}`, url: enlaceRuta(d) })
      }
      return {
        id: PREFIJO + avisarEn,
        at: Date.parse(avisarEn),
        titulo: uno ? uno.para.titulo : `${ps.length} cosas para preparar`,
        cuerpo: uno ? cuando(uno) : paras.map((p) => p.para.titulo).join(", "),
        items: ps.map((p) => (uno ? p.texto : `${p.texto} (${p.para.titulo})`)),
        acciones,
        link: "/app/preparativos",
      }
    })
}

/** Los preparativos que cubre un aviso marcado «Listo» (los pendientes de esa hora). */
export function preparativosDeAviso(avisoId: string, items: Preparativo[]): Preparativo[] {
  if (!avisoId.startsWith(PREFIJO)) return []
  const avisarEn = avisoId.slice(PREFIJO.length)
  return items.filter((p) => p.avisarEn === avisarEn && p.estado === "pendiente")
}
