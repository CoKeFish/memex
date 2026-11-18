// Asuntos en árbol (puro): cada asunto en curso con sus subasuntos adentro, a cualquier
// profundidad (el programa con la beca, la beca con sus estadías). Un subasunto cuyo padre no
// está en la lista (cerrado, silenciado o filtrado) sube a la raíz: nada se pierde. El orden usa
// la fecha más próxima de todo el grupo (el viaje sube si la estadía es mañana aunque el viaje no
// tenga fecha propia).
import type { Asunto } from "@/data/asuntos"

export interface NodoAsunto {
  asunto: Asunto
  hijos: NodoAsunto[]
}

const PRIO = { alta: 0, normal: 1, baja: 2 } as const

interface Orden {
  prio: number
  fecha: string
}

function compara(a: Orden, b: Orden): number {
  if (a.prio !== b.prio) return a.prio - b.prio
  return a.fecha < b.fecha ? -1 : a.fecha > b.fecha ? 1 : 0
}

export function arbolDeAsuntos(items: Asunto[]): NodoAsunto[] {
  const ids = new Set(items.map((a) => a.id))
  const hijosDe = new Map<number, Asunto[]>()
  const raiz: Asunto[] = []
  for (const a of items) {
    if (a.parentId != null && ids.has(a.parentId) && a.parentId !== a.id) {
      hijosDe.set(a.parentId, [...(hijosDe.get(a.parentId) ?? []), a])
    } else {
      raiz.push(a)
    }
  }
  const vistos = new Set<number>()
  const armar = (a: Asunto): { nodo: NodoAsunto; orden: Orden } => {
    vistos.add(a.id)
    const hijos = (hijosDe.get(a.id) ?? [])
      .filter((h) => !vistos.has(h.id)) // defensa ante un ciclo
      .map(armar)
      .sort((x, y) => compara(x.orden, y.orden))
    const propia: Orden = { prio: PRIO[a.priority], fecha: a.dueOn ?? a.proximaFecha ?? "9999" }
    const orden = [propia, ...hijos.map((h) => h.orden)].sort(compara)[0]
    return { nodo: { asunto: a, hijos: hijos.map((h) => h.nodo) }, orden }
  }
  return raiz
    .map(armar)
    .sort((x, y) => compara(x.orden, y.orden))
    .map((x) => x.nodo)
}
