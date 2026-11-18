import { describe, expect, it } from "vitest"
import { comandoDe, sugerencias } from "./comandos"
import { medidas } from "./fotos"

describe("comandoDe", () => {
  it("reconoce el comando, con dato, mayúsculas y otros nombres", () => {
    expect(comandoDe("/nuevo")).toBe("nuevo")
    expect(comandoDe("  /Nuevo viaje a Lima")).toBe("nuevo")
    expect(comandoDe("/reset")).toBe("nuevo")
    expect(comandoDe("/retomar id:12")).toBe("retomar")
    expect(comandoDe("/undo")).toBe("deshacer")
  })

  it("no confunde un mensaje normal ni un comando que no existe", () => {
    expect(comandoDe("nuevo")).toBeNull()
    expect(comandoDe("pagué 20/30 de la cuota")).toBeNull()
    expect(comandoDe("/")).toBeNull()
    expect(comandoDe("/noexiste")).toBeNull()
  })
})

describe("sugerencias", () => {
  it("ofrece los que calzan con lo escrito y calla al pasar al dato", () => {
    expect(sugerencias("/").length).toBeGreaterThan(8)
    expect(sugerencias("/re").map((c) => c.nombre)).toEqual(["retomar", "reintentar"])
    expect(sugerencias("/retomar 2")).toEqual([])
    expect(sugerencias("hola")).toEqual([])
  })
})

describe("medidas", () => {
  it("achica al lado máximo sin deformar y nunca agranda", () => {
    expect(medidas(4000, 3000)).toEqual({ ancho: 2000, alto: 1500 })
    expect(medidas(3000, 4000)).toEqual({ ancho: 1500, alto: 2000 })
    expect(medidas(1280, 720)).toEqual({ ancho: 1280, alto: 720 })
  })
})
