import { describe, expect, it } from "vitest"
import { ApiError } from "@/lib/api"
import {
  buscarEnEspera,
  enviarColaCon,
  guardarCon,
  leerCola,
  nombreDe,
  quitarDeCola,
  vistaDeEspera,
  type Medios,
  type PorGuardar,
} from "./guardados"

function almacen() {
  const datos = new Map<string, string>()
  return {
    getItem: (k: string) => datos.get(k) ?? null,
    setItem: (k: string, v: string) => void datos.set(k, v),
  }
}

type Almacen = ReturnType<typeof almacen>
type Enviar = Medios["enviar"]

const item = (texto: string): PorGuardar => ({ texto, titulo: "", origen: "compartir" })
const sinRed: Enviar = () => Promise.reject(new TypeError("Failed to fetch"))
const entra: Enviar = async () => ({ nuevo: true })
const con = (a: Almacen, enviar: Enviar, plazoMs = 1_000): Medios => ({ almacen: a, enviar, plazoMs })
const pausa = (ms: number) => new Promise((r) => setTimeout(r, ms))
const textos = (a: Almacen) => leerCola(a).map((p) => p.texto)

describe("Guardados", () => {
  it("nombra por el título, si no por la nota, si no por el enlace sin protocolo", () => {
    expect(nombreDe({ titulo: " Una herramienta ", texto: "nota", url: "https://x.com" })).toBe("Una herramienta")
    expect(nombreDe({ titulo: "", texto: "mi nota", url: "https://x.com" })).toBe("mi nota")
    expect(nombreDe({ titulo: "", texto: "", url: "https://www.ejemplo.com/a" })).toBe("ejemplo.com/a")
  })

  it("dice si era nuevo o ya estaba", async () => {
    const a = almacen()
    expect(await guardarCon(item("https://a.com"), con(a, entra))).toBe("guardado")
    expect(await guardarCon(item("https://a.com"), con(a, async () => ({ nuevo: false })))).toBe("repetido")
    expect(leerCola(a)).toEqual([])
  })

  it("sin conexión lo deja en la cola y lo envía después, en orden", async () => {
    const a = almacen()
    expect(await guardarCon(item("uno"), con(a, sinRed))).toBe("en_cola")
    expect(await guardarCon(item("dos"), con(a, sinRed))).toBe("en_cola")
    expect(textos(a)).toEqual(["uno", "dos"])

    // Sigue sin conexión: nada se pierde.
    expect(await enviarColaCon(con(a, sinRed))).toBe(0)
    expect(leerCola(a)).toHaveLength(2)

    const enviados: PorGuardar[] = []
    const n = await enviarColaCon(
      con(a, async (p) => {
        enviados.push(p)
        return { nuevo: true }
      }),
    )
    expect(n).toBe(2)
    // Al servidor va solo lo que se quiso guardar, sin lo que la cola anota para sí.
    expect(enviados).toEqual([item("uno"), item("dos")])
    expect(leerCola(a)).toEqual([])
  })

  it("un rechazo del servidor no se encola ni traba la cola", async () => {
    const a = almacen()
    const rechaza: Enviar = () => Promise.reject(new ApiError(422, "no hay nada que guardar"))
    await expect(guardarCon(item(" "), con(a, rechaza))).rejects.toBeInstanceOf(ApiError)
    expect(leerCola(a)).toEqual([])

    await guardarCon(item("malo"), con(a, sinRed))
    await guardarCon(item("bueno"), con(a, sinRed))
    const n = await enviarColaCon(con(a, (p) => (p.texto === "malo" ? rechaza(p) : entra(p))))
    expect(n).toBe(1)
    expect(leerCola(a)).toEqual([])
  })

  it("si la conexión se cae a mitad de la cola, queda lo que faltaba", async () => {
    const a = almacen()
    for (const t of ["uno", "dos", "tres"]) await guardarCon(item(t), con(a, sinRed))
    const n = await enviarColaCon(con(a, (p) => (p.texto === "uno" ? entra(p) : sinRed(p))))
    expect(n).toBe(1)
    expect(textos(a)).toEqual(["dos", "tres"])
  })

  it("si el PC no contesta, no se queda esperando: vence el plazo y va a la cola", async () => {
    const a = almacen()
    const nuncaContesta: Enviar = () => new Promise(() => {})
    expect(await guardarCon(item("uno"), con(a, nuncaContesta, 10))).toBe("en_cola")
    expect(textos(a)).toEqual(["uno"])
    // Enviar la cola tampoco se cuelga, y lo deja donde estaba.
    expect(await enviarColaCon(con(a, nuncaContesta, 10))).toBe(0)
    expect(textos(a)).toEqual(["uno"])
  })

  it("lo que entró después de vencer el plazo sale de la cola (no se manda dos veces)", async () => {
    const a = almacen()
    const lento: Enviar = async () => {
      await pausa(40)
      return { nuevo: true }
    }
    expect(await guardarCon(item("una nota"), con(a, lento, 5))).toBe("en_cola")
    expect(textos(a)).toEqual(["una nota"])
    await pausa(80)
    expect(leerCola(a)).toEqual([])
  })

  it("si ya se sabe que no hay conexión, va directo a la cola sin probar el servidor", async () => {
    const a = almacen()
    let llamadas = 0
    const cuenta: Enviar = async () => {
      llamadas++
      return { nuevo: true }
    }
    expect(await guardarCon(item("uno"), con(a, cuenta), true)).toBe("en_cola")
    expect(llamadas).toBe(0)
    expect(textos(a)).toEqual(["uno"])
  })

  it("lo mismo dos veces en espera es uno solo", async () => {
    const a = almacen()
    await guardarCon(item("https://a.com"), con(a, sinRed))
    await guardarCon(item("https://a.com"), con(a, sinRed))
    await guardarCon(item("otra cosa"), con(a, sinRed))
    expect(textos(a)).toEqual(["https://a.com", "otra cosa"])
  })

  it("lo que se borra de la cola no se envía, y lo que llega mientras se envía sí", async () => {
    const a = almacen()
    for (const t of ["uno", "dos", "tres"]) await guardarCon(item(t), con(a, sinRed))
    const enviados: string[] = []
    const n = await enviarColaCon(
      con(a, async (p) => {
        enviados.push(p.texto)
        if (p.texto === "uno") {
          // Mientras sale el primero: la persona borra «dos» y comparte algo más.
          quitarDeCola(leerCola(a).find((x) => x.texto === "dos")!.id, a)
          await guardarCon(item("cuatro"), con(a, sinRed))
        }
        return { nuevo: true }
      }),
    )
    expect(enviados).toEqual(["uno", "tres", "cuatro"])
    expect(n).toBe(3)
    expect(leerCola(a)).toEqual([])
  })

  it("lee lo que quedó en la cola de la versión anterior (sin id ni fecha)", async () => {
    const a = almacen()
    a.setItem("memex:guardados:cola", JSON.stringify([item("viejo"), { basura: true }, item("otro viejo")]))
    expect(textos(a)).toEqual(["viejo", "otro viejo"])
    expect(new Set(leerCola(a).map((x) => x.id)).size).toBe(2)
    expect(await enviarColaCon(con(a, entra))).toBe(2)
    expect(leerCola(a)).toEqual([])
  })

  it("muestra lo que espera con el enlace que traiga y el mismo nombre que tendrá guardado", () => {
    expect(vistaDeEspera({ titulo: "Una herramienta", texto: "https://x.com/a?b=1" })).toEqual({
      url: "https://x.com/a?b=1",
      nombre: "Una herramienta",
    })
    expect(vistaDeEspera({ titulo: "", texto: "mira esto https://www.ejemplo.com/a" })).toEqual({
      url: "https://www.ejemplo.com/a",
      nombre: "mira esto",
    })
    expect(vistaDeEspera({ titulo: "", texto: "https://www.ejemplo.com/a" }).nombre).toBe("ejemplo.com/a")
    expect(vistaDeEspera({ titulo: "", texto: "comprar pilas" })).toEqual({ url: null, nombre: "comprar pilas" })
  })

  it("la búsqueda también filtra lo que espera", async () => {
    const a = almacen()
    await guardarCon({ texto: "https://a.com", titulo: "Receta de arepas", origen: "compartir" }, con(a, sinRed))
    await guardarCon(item("comprar pilas"), con(a, sinRed))
    const cola = leerCola(a)
    expect(buscarEnEspera(cola, "")).toHaveLength(2)
    expect(buscarEnEspera(cola, " AREPAS ").map((x) => x.titulo)).toEqual(["Receta de arepas"])
    expect(buscarEnEspera(cola, "pilas").map((x) => x.texto)).toEqual(["comprar pilas"])
    expect(buscarEnEspera(cola, "nada")).toEqual([])
  })
})
