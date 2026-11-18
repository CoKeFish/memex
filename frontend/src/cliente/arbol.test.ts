import { describe, expect, it } from "vitest"
import type { Asunto } from "@/data/asuntos"
import { arbolDeAsuntos } from "./arbol"

function a(id: number, extra: Partial<Asunto> = {}): Asunto {
  return {
    id,
    name: `A${id}`,
    priority: "normal",
    dueOn: null,
    proximaFecha: null,
    parentId: null,
    parentName: null,
    children: 0,
    ...extra,
  } as Asunto
}

describe("arbolDeAsuntos", () => {
  it("mete los subasuntos dentro de su padre", () => {
    const arbol = arbolDeAsuntos([a(1), a(2, { parentId: 1 }), a(3, { parentId: 1 }), a(4)])
    expect(arbol.map((n) => n.asunto.id)).toEqual([1, 4])
    expect(arbol[0].hijos.map((h) => h.asunto.id)).toEqual([2, 3])
  })

  it("arma varios niveles (los nietos no se pierden)", () => {
    const arbol = arbolDeAsuntos([a(1), a(2, { parentId: 1 }), a(3, { parentId: 2 })])
    expect(arbol).toHaveLength(1)
    expect(arbol[0].hijos[0].hijos.map((h) => h.asunto.id)).toEqual([3])
  })

  it("un subasunto cuyo padre no está en la lista sube a la raíz", () => {
    const arbol = arbolDeAsuntos([a(2, { parentId: 99 })])
    expect(arbol.map((n) => n.asunto.id)).toEqual([2])
  })

  it("el grupo se ordena por la fecha más próxima de cualquiera de sus asuntos", () => {
    const arbol = arbolDeAsuntos([
      a(1),
      a(2, { parentId: 1 }),
      a(5, { parentId: 2, proximaFecha: "2026-10-20" }),
      a(3, { dueOn: "2026-10-25" }),
    ])
    expect(arbol.map((n) => n.asunto.id)).toEqual([1, 3])
  })
})
