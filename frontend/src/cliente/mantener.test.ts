import { describe, expect, it } from "vitest"
import { esToqueEnFila } from "./mantener"

/** Un nodo mínimo con lo que `esToqueEnFila` mira: quién contiene a quién y `closest`. */
class Nodo {
  padre: Nodo | null = null
  control: boolean
  constructor(control = false) {
    this.control = control
  }
  con(hijo: Nodo): Nodo {
    hijo.padre = this
    return hijo
  }
  contains(otro: unknown): boolean {
    for (let n = otro as Nodo | null; n; n = n.padre) if (n === this) return true
    return false
  }
  closest(): Nodo | null {
    if (this.control) return this
    return this.padre ? this.padre.closest() : null
  }
}

// `enLaFila` exige un Node del DOM: en las pruebas (sin navegador) lo hace pasar esta clase.
Object.defineProperty(globalThis, "Node", { value: Nodo, configurable: true })

function clic(fila: Nodo, target: Nodo): Parameters<typeof esToqueEnFila>[0] {
  return { target, currentTarget: fila } as unknown as Parameters<typeof esToqueEnFila>[0]
}

describe("esToqueEnFila", () => {
  it("cuenta el clic en cualquier parte de la fila que no sea un control", () => {
    const fila = new Nodo()
    const hora = fila.con(new Nodo())
    const lugar = fila.con(new Nodo()).con(new Nodo())
    expect(esToqueEnFila(clic(fila, fila))).toBe(true)
    expect(esToqueEnFila(clic(fila, hora))).toBe(true)
    expect(esToqueEnFila(clic(fila, lugar))).toBe(true)
  })

  it("no cuenta el clic en un botón de la fila ni en lo que hay dentro de él", () => {
    const fila = new Nodo()
    const boton = fila.con(new Nodo(true))
    const icono = boton.con(new Nodo())
    expect(esToqueEnFila(clic(fila, boton))).toBe(false)
    expect(esToqueEnFila(clic(fila, icono))).toBe(false)
  })

  it("no cuenta lo que pasa en una hoja de la fila, que se pinta fuera de ella", () => {
    const fila = new Nodo()
    const enLaHoja = new Nodo().con(new Nodo())
    expect(esToqueEnFila(clic(fila, enLaHoja))).toBe(false)
  })

  it("si la fila vive dentro de un control, el clic sigue siendo de la fila", () => {
    const tarjeta = new Nodo(true)
    const fila = tarjeta.con(new Nodo())
    const texto = fila.con(new Nodo())
    expect(esToqueEnFila(clic(fila, texto))).toBe(true)
  })
})
