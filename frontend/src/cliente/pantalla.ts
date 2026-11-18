// «Lo que estás viendo»: cada página describe en palabras lo que tiene en pantalla y el micrófono
// flotante lo manda junto con la nota de voz. Así «mete la estadía dentro de la beca» se entiende
// sin repetir nombres: el asistente sabe qué asunto está abierto y con qué ids actuar.
import { createContext, useContext, useEffect } from "react"
import type { NodoAsunto } from "./arbol"

export interface Pantalla {
  contexto: string
  setContexto: (texto: string) => void
}

export const PantallaCtx = createContext<Pantalla>({ contexto: "", setContexto: () => {} })

/** Declara lo que la página muestra mientras está montada (vacío = lo que diga la ruta). */
export function usePantalla(texto: string) {
  const { setContexto } = useContext(PantallaCtx)
  useEffect(() => {
    setContexto(texto)
    return () => setContexto("")
  }, [texto, setContexto])
}

/** Lo que dice cada sección cuando la página no declaró nada más preciso. */
export function contextoDeRuta(pathname: string): string {
  const p = pathname.replace(/\/+$/, "")
  if (p === "/app") return "la pantalla Hoy (agenda del día, tareas que tocan, pagos y avisos)"
  if (p.startsWith("/app/agenda")) return "la agenda (eventos de los próximos días)"
  if (p.startsWith("/app/pendientes")) return "la lista de tareas pendientes"
  if (p.startsWith("/app/plata")) return "Plata (gastos, ingresos, pagos pendientes y suscripciones)"
  if (p.startsWith("/app/avisos")) return "los avisos"
  if (p.startsWith("/app/mapa")) return "el mapa"
  if (p.startsWith("/app/inventario")) return "las colecciones (cosas anotadas por colección y la lista de compras)"
  if (p.startsWith("/app/asuntos/")) return `el asunto ${p.split("/").pop() ?? ""}`
  return ""
}

const MAX_LINEAS = 80

/** El árbol de asuntos en texto, con ids, para que el asistente pueda actuar sobre cada uno. */
export function describirArbol(nodos: NodoAsunto[]): string {
  const lineas: string[] = []
  const recorrer = (ns: NodoAsunto[], nivel: number) => {
    for (const n of ns) {
      if (lineas.length >= MAX_LINEAS) return
      const a = n.asunto
      const estado = a.status === "candidato" ? ", por confirmar" : ""
      lineas.push(`${"  ".repeat(nivel)}- «${a.name}» (asunto ${a.id}${estado})`)
      recorrer(n.hijos, nivel + 1)
    }
  }
  recorrer(nodos, 0)
  return lineas.join("\n")
}
