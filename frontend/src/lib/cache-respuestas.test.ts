import { describe, expect, it } from "vitest"
import {
  Copias,
  LIMITE_BLOB_BYTES,
  PlazoVencido,
  almacenEnMemoria,
  cabe,
  conPlazo,
  paraPodar,
} from "./cache-respuestas"

describe("paraPodar", () => {
  it("no poda por debajo del límite y saca las más viejas por encima", () => {
    const e = [
      { clave: "/a", en: 30 },
      { clave: "/b", en: 10 },
      { clave: "/c", en: 20 },
    ]
    expect(paraPodar(e, 3)).toEqual([])
    expect(paraPodar(e, 2)).toEqual(["/b"])
    expect(paraPodar(e, 1)).toEqual(["/b", "/c"])
  })
})

describe("cabe", () => {
  it("guarda JSON de cualquier tamaño y adjuntos solo hasta el límite", () => {
    expect(cabe({ items: [] })).toBe(true)
    expect(cabe(undefined)).toBe(false)
    expect(cabe(new Blob(["x"]))).toBe(true)
    expect(cabe({ size: LIMITE_BLOB_BYTES + 1 })).toBe(true) // un objeto con `size` no es un Blob
  })
})

describe("conPlazo", () => {
  it("devuelve el valor si llega a tiempo y PlazoVencido si no", async () => {
    await expect(conPlazo(Promise.resolve(7), 50)).resolves.toBe(7)
    const lenta = new Promise<number>((r) => setTimeout(() => r(1), 80))
    await expect(conPlazo(lenta, 10)).rejects.toBeInstanceOf(PlazoVencido)
    await expect(conPlazo(Promise.reject(new Error("otra")), 50)).rejects.toThrow("otra")
  })
})

describe("Copias", () => {
  it("guarda, lee y poda por antigüedad", async () => {
    const c = new Copias(almacenEnMemoria(), 2)
    await c.guardar("/tareas", { count: 1 }, 100)
    await c.guardar("/calendar/events", { items: [] }, 200)
    await c.guardar("/notifications", { items: [] }, 300)
    expect((await c.leer<{ count: number }>("/tareas"))?.valor).toEqual({ count: 1 })
    expect((await c.leer("/tareas"))?.en).toBe(100)
    await c.podar()
    expect(await c.leer("/tareas")).toBeUndefined()
    expect(await c.leer("/notifications")).toBeDefined()
  })

  it("un almacén roto no rompe la lectura ni la escritura", async () => {
    const roto = {
      leer: async () => {
        throw new Error("cuota")
      },
      guardar: async () => {
        throw new Error("cuota")
      },
      listar: async () => [],
      borrar: async () => {},
    }
    const c = new Copias(roto)
    await expect(c.guardar("/x", 1)).resolves.toBeUndefined()
    await expect(c.leer("/x")).resolves.toBeUndefined()
  })
})
