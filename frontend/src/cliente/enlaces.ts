// Los enlaces de algo (un evento, una tarea) listos para ofrecer: los que trae el propio evento y
// los de sus mensajes, uno por destino y del más útil al menos (puro). Qué es cada enlace lo decide
// el servidor (`memex.documentos.enlaces`); acá solo se juntan y se les pone nombre.
import type { EnlaceUtil, TipoEnlace } from "@/types/domain"

const ORDEN: TipoEnlace[] = [
  "reunion",
  "transmision",
  "entrada",
  "pagina",
  "inscripcion",
  "grupo",
  "otro",
  "sitio",
  "red",
]

const NOMBRE: Partial<Record<TipoEnlace, string>> = {
  reunion: "Entrar a la reunión",
  transmision: "Ver la transmisión",
  entrada: "Mi entrada",
  pagina: "Página del evento",
  inscripcion: "Inscripción",
  grupo: "Grupo",
  sitio: "Sitio web",
}

/** Cómo se llama el enlace en la app: por lo que hace o, si no se sabe, por lo que decía el
 * mensaje justo antes; en último caso, el sitio. */
export function nombreEnlace(e: Pick<EnlaceUtil, "tipo" | "etiqueta" | "host">): string {
  return NOMBRE[e.tipo] ?? (e.etiqueta || e.host)
}

/** El renglón chico debajo del nombre: el sitio al que lleva (distingue dos «Entrar a la reunión»).
 * La frase del mensaje no va: junto a un nombre que ya dice qué es, confunde más de lo que ayuda. */
export function detalleEnlace(e: Pick<EnlaceUtil, "host">): string {
  return e.host
}

interface ConEnlaces {
  fecha: string
  enlaces: EnlaceUtil[]
}

/** Los enlaces propios y los de los mensajes en una sola lista: uno por destino (gana el propio y,
 * entre mensajes, el más reciente), del más útil al menos. De dos escrituras del mismo destino se
 * conserva la dirección más completa: la del Zoom con su contraseña, no la pelada. */
export function juntarEnlaces(propios: EnlaceUtil[], mensajes: ConEnlaces[]): EnlaceUtil[] {
  const recientes = [...mensajes].sort((a, b) => b.fecha.localeCompare(a.fecha))
  const porClave = new Map<string, EnlaceUtil>()
  for (const e of [...propios, ...recientes.flatMap((m) => m.enlaces)]) {
    const previo = porClave.get(e.clave)
    if (!previo) porClave.set(e.clave, e)
    else if (e.url.length > previo.url.length || (!previo.etiqueta && e.etiqueta))
      porClave.set(e.clave, {
        ...previo,
        url: e.url.length > previo.url.length ? e.url : previo.url,
        etiqueta: previo.etiqueta || e.etiqueta,
      })
  }
  // De qué mensaje es cada destino: el más reciente que lo trae. Lo que solo está en el evento
  // (no lo dice ningún mensaje) cuenta como lo más nuevo: lo puso la persona o su calendario.
  const visto = new Map<string, string>()
  for (const m of mensajes)
    for (const e of m.enlaces) if ((visto.get(e.clave) ?? "") < m.fecha) visto.set(e.clave, m.fecha)
  const fecha = (e: EnlaceUtil) => visto.get(e.clave) ?? "9999"
  const rango = (t: TipoEnlace) => (ORDEN.includes(t) ? ORDEN.indexOf(t) : ORDEN.length)
  // Dentro de un mismo tipo va primero lo último que se dijo: si la serie decía una sala y el
  // aviso de esta semana trae otra, la de esta semana es la que sirve.
  return [...porClave.values()].sort(
    (a, b) => rango(a.tipo) - rango(b.tipo) || fecha(b).localeCompare(fecha(a)),
  )
}

/** Los enlaces para actuar sobre la cosa misma: entrar, verla, la entrada, su página, inscribirse,
 * su grupo. Lo demás (una grabación, crear una cuenta, la web) es de consulta. */
const IMPORTANTES = new Set<TipoEnlace>(["reunion", "transmision", "entrada", "pagina", "inscripcion", "grupo"])

/** Los importantes por un lado y los otros por otro, para no ofrecerlos revueltos. */
export function separarEnlaces(enlaces: EnlaceUtil[]): { importantes: EnlaceUtil[]; otros: EnlaceUtil[] } {
  return {
    importantes: enlaces.filter((e) => IMPORTANTES.has(e.tipo)),
    otros: enlaces.filter((e) => !IMPORTANTES.has(e.tipo)),
  }
}

/** El enlace para entrar ya (la reunión o la transmisión), si el evento lo trae. */
export function enlaceParaEntrar(enlaces: EnlaceUtil[] | undefined): EnlaceUtil | null {
  return (enlaces ?? []).find((e) => e.tipo === "reunion" || e.tipo === "transmision") ?? null
}

const URL_EN_TEXTO = /https?:\/\/[^\s<>"'\])]+/g

/** Un texto partido en trozos de texto y de enlace, para que los enlaces se puedan tocar. */
export function partirEnlaces(texto: string): { texto: string; url?: string }[] {
  const out: { texto: string; url?: string }[] = []
  let i = 0
  for (const m of texto.matchAll(URL_EN_TEXTO)) {
    const url = m[0].replace(/[.,;:!?*_~]+$/, "")
    const ini = m.index ?? 0
    if (ini > i) out.push({ texto: texto.slice(i, ini) })
    out.push({ texto: url, url })
    i = ini + url.length
  }
  if (i < texto.length) out.push({ texto: texto.slice(i) })
  return out
}
