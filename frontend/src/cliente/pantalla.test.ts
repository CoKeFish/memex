import { describe, expect, it } from "vitest"
import type { Asunto } from "@/data/asuntos"
import type { NodoAsunto } from "./arbol"
import { contextoDeRuta, describirArbol } from "./pantalla"

function nodo(id: number, name: string, hijos: NodoAsunto[] = [], status = "abierto"): NodoAsunto {
  return { asunto: { id, name, status } as Asunto, hijos }
}

describe("describirArbol", () => {
  it("lista cada asunto con su id y sangría por nivel", () => {
    const txt = describirArbol([nodo(1, "Beca", [nodo(2, "Estadía", [], "candidato")]), nodo(3, "Curso")])
    expect(txt).toBe("- «Beca» (asunto 1)\n  - «Estadía» (asunto 2, por confirmar)\n- «Curso» (asunto 3)")
  })
})

describe("contextoDeRuta", () => {
  it("nombra la sección", () => {
    expect(contextoDeRuta("/app")).toContain("Hoy")
    expect(contextoDeRuta("/app/plata/")).toContain("Plata")
    expect(contextoDeRuta("/app/chat")).toBe("")
  })
})
