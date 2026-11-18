import { describe, expect, it } from "vitest"
import type { EnlaceUtil, TipoEnlace } from "@/types/domain"
import {
  detalleEnlace,
  enlaceParaEntrar,
  juntarEnlaces,
  nombreEnlace,
  partirEnlaces,
  separarEnlaces,
} from "./enlaces"

function enlace(tipo: TipoEnlace, clave: string, etiqueta = ""): EnlaceUtil {
  return { url: `https://${clave}`, tipo, etiqueta, host: clave.split("/")[0], clave }
}

describe("juntarEnlaces", () => {
  it("deja uno por destino y pone primero lo más útil", () => {
    const propios = [enlace("reunion", "meet.google.com/abc")]
    const mensajes = [
      { fecha: "2026-11-01T10:00:00Z", enlaces: [enlace("pagina", "luma.com/demo"), enlace("otro", "ejemplo.org/bases")] },
      {
        fecha: "2026-11-05T10:00:00Z",
        enlaces: [enlace("grupo", "chat.whatsapp.com/x"), enlace("reunion", "meet.google.com/abc", "Enlace")],
      },
    ]
    expect(juntarEnlaces(propios, mensajes).map((e) => e.clave)).toEqual([
      "meet.google.com/abc",
      "luma.com/demo",
      "chat.whatsapp.com/x",
      "ejemplo.org/bases",
    ])
  })

  it("entre dos salas distintas va primero la del mensaje más reciente", () => {
    const mensajes = [
      { fecha: "2026-11-01T10:00:00Z", enlaces: [enlace("reunion", "meet.google.com/vieja")] },
      { fecha: "2026-11-09T10:00:00Z", enlaces: [enlace("reunion", "meet.google.com/nueva")] },
    ]
    expect(juntarEnlaces([], mensajes)[0].clave).toBe("meet.google.com/nueva")
  })
})

describe("lo último que se dijo va primero", () => {
  it("la sala del aviso de esta semana va antes que la que decía la serie", () => {
    // La serie trae en su detalle la sala de la primera sesión, que también está en un mensaje viejo.
    const propios = [enlace("reunion", "meet.google.com/primera")]
    const mensajes = [
      { fecha: "2026-11-10T10:00:00Z", enlaces: [enlace("reunion", "meet.google.com/primera")] },
      { fecha: "2026-11-17T10:00:00Z", enlaces: [enlace("reunion", "zoom.us/j/1")] },
    ]
    expect(juntarEnlaces(propios, mensajes).map((e) => e.clave)).toEqual(["zoom.us/j/1", "meet.google.com/primera"])
  })

  it("lo que solo está en el evento (lo puso la persona) va primero", () => {
    const propios = [enlace("reunion", "meet.google.com/a-mano")]
    const mensajes = [{ fecha: "2026-11-17T10:00:00Z", enlaces: [enlace("reunion", "zoom.us/j/1")] }]
    expect(juntarEnlaces(propios, mensajes)[0].clave).toBe("meet.google.com/a-mano")
  })
})

describe("la misma sala escrita dos veces", () => {
  it("queda una sola, con la dirección más completa y en el lugar de la primera", () => {
    const pelada = { ...enlace("reunion", "zoom.us/j/1"), url: "https://zoom.us/j/1" }
    const completa = { ...enlace("reunion", "zoom.us/j/1", "Unirme por Zoom"), url: "https://zoom.us/j/1?pwd=abc" }
    const mensajes = [{ fecha: "2026-11-17T10:00:00Z", enlaces: [completa, enlace("otro", "ejemplo.org/cuenta")] }]
    const juntos = juntarEnlaces([pelada], mensajes)
    expect(juntos.map((e) => e.url)).toEqual(["https://zoom.us/j/1?pwd=abc", "https://ejemplo.org/cuenta"])
    expect(juntos[0].etiqueta).toBe("Unirme por Zoom")
  })
})

describe("separarEnlaces", () => {
  it("deja aparte los que no son para actuar sobre la cosa misma", () => {
    const { importantes, otros } = separarEnlaces([
      enlace("reunion", "zoom.us/j/1"),
      enlace("grupo", "chat.whatsapp.com/x"),
      enlace("otro", "ejemplo.org/grabacion", "La grabación"),
      enlace("sitio", "ejemplo.org"),
    ])
    expect(importantes.map((e) => e.tipo)).toEqual(["reunion", "grupo"])
    expect(otros.map((e) => e.tipo)).toEqual(["otro", "sitio"])
  })
})

describe("cómo se nombra un enlace", () => {
  it("por lo que hace cuando se sabe", () => {
    const e = enlace("reunion", "meet.google.com/abc", "Enlace para unirse")
    expect(nombreEnlace(e)).toBe("Entrar a la reunión")
    expect(detalleEnlace(e)).toBe("meet.google.com")
  })

  it("por lo que decía el mensaje cuando no", () => {
    const e = enlace("otro", "ejemplo.org/bases", "Bases del concurso")
    expect(nombreEnlace(e)).toBe("Bases del concurso")
    expect(detalleEnlace(e)).toBe("ejemplo.org")
    expect(nombreEnlace(enlace("otro", "ejemplo.org/x"))).toBe("ejemplo.org")
  })
})

describe("enlaceParaEntrar", () => {
  it("solo la reunión o la transmisión", () => {
    expect(enlaceParaEntrar([enlace("pagina", "luma.com/demo")])).toBeNull()
    expect(enlaceParaEntrar([enlace("pagina", "luma.com/demo"), enlace("reunion", "zoom.us/j/1")])?.clave).toBe(
      "zoom.us/j/1",
    )
    expect(enlaceParaEntrar(undefined)).toBeNull()
  })
})

describe("partirEnlaces", () => {
  it("separa los enlaces del texto sin llevarse el punto final", () => {
    expect(partirEnlaces("Entra a https://ejemplo.org/a. Gracias")).toEqual([
      { texto: "Entra a " },
      { texto: "https://ejemplo.org/a", url: "https://ejemplo.org/a" },
      { texto: ". Gracias" },
    ])
    expect(partirEnlaces("sin enlaces")).toEqual([{ texto: "sin enlaces" }])
  })
})
