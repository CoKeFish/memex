import { describe, expect, it } from "vitest"
import { humanLlmError, unresolvedErrors, type CallLike } from "./llm-errors"

function call(over: Partial<CallLike> & { id: number }): CallLike {
  return { createdAt: "2026-09-12T15:00:00Z", status: "ok", errorMessage: null, inboxId: 1, ...over }
}

describe("humanLlmError", () => {
  it("traduce la jerga a una frase", () => {
    expect(humanLlmError("truncated (length)")).toMatch(/se cortó por larga/)
    expect(humanLlmError("llm error 0: network error on POST /chat/completions")).toMatch(
      /conexión/,
    )
    expect(humanLlmError(null)).toMatch(/sin dejar mensaje/)
  })

  it("deja el texto original si no lo reconoce", () => {
    expect(humanLlmError("algo rarísimo")).toBe("algo rarísimo")
  })
})

describe("unresolvedErrors", () => {
  it("descarta el error de un mensaje que después salió bien", () => {
    const calls = [
      call({ id: 1, status: "error", errorMessage: "truncated (length)", createdAt: "2026-09-12T15:29:00Z" }),
      call({ id: 2, status: "error", errorMessage: "truncated (length)", createdAt: "2026-09-12T15:34:00Z" }),
      call({ id: 3, status: "ok", createdAt: "2026-09-12T15:37:00Z" }),
    ]
    expect(unresolvedErrors(calls)).toEqual([])
  })

  it("mantiene el error cuyo último intento falló, y el que no tiene mensaje asociado", () => {
    const calls = [
      call({ id: 1, status: "ok", createdAt: "2026-09-12T15:00:00Z" }),
      call({ id: 2, status: "error", errorMessage: "x", createdAt: "2026-09-12T16:00:00Z" }),
      call({ id: 3, status: "error", errorMessage: "y", inboxId: null }),
      call({ id: 4, status: "error", errorMessage: "z", inboxId: 7 }),
    ]
    expect(unresolvedErrors(calls).map((c) => c.id)).toEqual([2, 3, 4])
  })
})
