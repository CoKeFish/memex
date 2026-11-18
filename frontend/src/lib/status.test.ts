import { describe, expect, it } from "vitest"
import { inboxStatus } from "./status"

const bulk = { tier: "blacklist" }
const batch = { tier: "batch" }

describe("inboxStatus", () => {
  it("un bulk rescatado por el gate y procesado NO es «ignorado»", () => {
    expect(
      inboxStatus({ classification: bulk, extracted: true, relevanceEffective: "relevant" }),
    ).toEqual({ tone: "ok", label: "Procesado · rescatado de lista negra" })
    expect(inboxStatus({ classification: bulk, relevanceEffective: "relevant" })).toEqual({
      tone: "review",
      label: "Rescatado · sin procesar",
    })
  })

  it("un bulk no relevante o sin veredicto sigue en gris", () => {
    expect(inboxStatus({ classification: bulk, relevanceEffective: "not_relevant" })).toEqual({
      tone: "filtered",
      label: "Ignorado (lista negra)",
    })
    expect(inboxStatus({ classification: bulk })).toEqual({
      tone: "filtered",
      label: "Lista negra · sin veredicto",
    })
  })

  it("un correo normal descartado por el gate no queda como «sin procesar»", () => {
    expect(inboxStatus({ classification: batch, relevanceEffective: "not_relevant" })).toEqual({
      tone: "filtered",
      label: "Descartado (no relevante)",
    })
  })

  it("relevante o sin decidir, pero todavía sin procesar, queda en revisión", () => {
    expect(inboxStatus({ classification: batch, relevanceEffective: "relevant" })).toEqual({
      tone: "review",
      label: "Relevante · sin procesar",
    })
    expect(inboxStatus({ classification: batch, relevanceEffective: "insufficient" }).tone).toBe(
      "review",
    )
    expect(inboxStatus({ classification: batch })).toEqual({
      tone: "review",
      label: "Clasificado · sin procesar",
    })
  })

  it("error, sin clasificar y procesado normal", () => {
    expect(inboxStatus({ processError: "boom", classification: bulk }).tone).toBe("error")
    expect(inboxStatus({})).toEqual({ tone: "pending", label: "Sin clasificar" })
    expect(inboxStatus({ classification: batch, summarized: true })).toEqual({
      tone: "ok",
      label: "Procesado",
    })
  })
})
