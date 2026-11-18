import { describe, expect, it } from "vitest"
import { burbujasDeGuardada, sinUltimoIntercambio, type Burbuja } from "./conversacion"

function b(de: "yo" | "memex", texto: string, aparte = false): Burbuja {
  return { id: `${de}-${texto}`, de, texto, aparte: aparte || undefined }
}

describe("sinUltimoIntercambio", () => {
  it("quita lo último que dije y lo que vino después", () => {
    const pantalla = [b("yo", "uno"), b("memex", "r1"), b("yo", "dos"), b("memex", "r2")]
    expect(sinUltimoIntercambio(pantalla).map((x) => x.texto)).toEqual(["uno", "r1"])
  })

  it("no confunde un comando ni un mensaje detenido con el último intercambio", () => {
    const pantalla = [
      b("yo", "uno"),
      b("memex", "r1"),
      b("yo", "dos"),
      b("memex", "r2"),
      b("yo", "esto va lento", true),
      b("memex", "⏹ Detenido."),
      b("yo", "¿Qué recuerdas de esta conversación?", true),
      b("memex", "Recuerdo 2 intercambios."),
    ]
    // El servidor deshace «dos»: en pantalla se va «dos» con todo lo que le siguió.
    expect(sinUltimoIntercambio(pantalla).map((x) => x.texto)).toEqual(["uno", "r1"])
  })

  it("sin nada que deshacer, deja la pantalla como está", () => {
    const pantalla = [b("memex", "Conversación nueva.")]
    expect(sinUltimoIntercambio(pantalla)).toEqual(pantalla)
  })
})

describe("burbujasDeGuardada", () => {
  it("vuelve a pintar texto, fotos y notas de voz de una conversación guardada", () => {
    const burbujas = burbujasDeGuardada([
      { de: "yo", texto: "guarda estos tiquetes", fotos: 2, voz: false },
      { de: "memex", texto: "Guardados.", fotos: 0, voz: false },
      { de: "yo", texto: "", fotos: 1, voz: false },
      { de: "yo", texto: "pagué diez mil de taxi", fotos: 0, voz: true },
    ])
    expect(burbujas.map((x) => [x.de, x.texto, x.fotos, x.audioSeg])).toEqual([
      ["yo", "guarda estos tiquetes", 2, undefined],
      ["memex", "Guardados.", undefined, undefined],
      ["yo", "", 1, undefined],
      ["yo", "pagué diez mil de taxi", undefined, undefined], // lo que se entendió del audio
    ])
  })
})
