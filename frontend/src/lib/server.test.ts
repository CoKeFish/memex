import { describe, expect, it } from "vitest"
import {
  SERVER_TOKEN_KEY,
  SERVER_URL_KEY,
  apiBaseFor,
  normalizeServerUrl,
  readServer,
  writeServer,
} from "./server"

describe("normalizeServerUrl", () => {
  it("agrega https, quita barras finales y un /api de más", () => {
    expect(normalizeServerUrl("  mi-pc.ejemplo.ts.net  ")).toBe("https://mi-pc.ejemplo.ts.net")
    expect(normalizeServerUrl("https://mi-pc.ejemplo.ts.net/")).toBe("https://mi-pc.ejemplo.ts.net")
    expect(normalizeServerUrl("https://mi-pc.ejemplo.ts.net/api/")).toBe("https://mi-pc.ejemplo.ts.net")
    expect(normalizeServerUrl("http://10.0.2.2:5173")).toBe("http://10.0.2.2:5173")
    expect(normalizeServerUrl("HTTP://Host:5173/panel/API")).toBe("http://host:5173/panel")
  })

  it("rechaza lo que no es una URL http(s)", () => {
    expect(normalizeServerUrl("")).toBeNull()
    expect(normalizeServerUrl("   ")).toBeNull()
    expect(normalizeServerUrl("ftp://x")).toBeNull()
    expect(normalizeServerUrl("https://")).toBeNull()
    expect(normalizeServerUrl("no es url://")).toBeNull()
  })
})

describe("apiBaseFor", () => {
  it("con servidor es `${url}/api`; sin servidor, el mismo origen", () => {
    expect(apiBaseFor("https://mi-pc.ejemplo.ts.net")).toBe("https://mi-pc.ejemplo.ts.net/api")
    expect(apiBaseFor(null)).toBe("/api")
    expect(apiBaseFor(null, "http://localhost:8787")).toBe("http://localhost:8787")
  })
})

describe("readServer / writeServer", () => {
  it("guarda y lee; vaciar borra la clave; sin storage queda vacío", () => {
    const data = new Map<string, string>()
    const storage = {
      getItem: (k: string) => data.get(k) ?? null,
      setItem: (k: string, v: string) => void data.set(k, v),
      removeItem: (k: string) => void data.delete(k),
    }
    writeServer(storage, { url: "https://x.ts.net", token: "abc" })
    expect(data.get(SERVER_URL_KEY)).toBe("https://x.ts.net")
    expect(data.get(SERVER_TOKEN_KEY)).toBe("abc")
    expect(readServer(storage)).toEqual({ url: "https://x.ts.net", token: "abc" })

    writeServer(storage, { url: "https://x.ts.net", token: null })
    expect(data.has(SERVER_TOKEN_KEY)).toBe(false)
    expect(readServer(storage)).toEqual({ url: "https://x.ts.net", token: null })

    expect(readServer(null)).toEqual({ url: null, token: null })
  })
})
