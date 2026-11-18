import { describe, expect, it } from "vitest"
import {
  INICIAL,
  VENTANA_FALLO_MS,
  alFallarSinCopia,
  alResponderServidor,
  alServirCopia,
  describirCopia,
  falloReciente,
} from "./conexion"

const T0 = Date.UTC(2026, 9, 24, 12, 0, 0) // 2026-10-24 12:00 UTC

describe("estado de conexión", () => {
  it("al servir una copia queda sin conexión y recuerda la copia MÁS VIEJA que se ve", () => {
    const a = alServirCopia(INICIAL, T0 - 5 * 60_000, T0)
    expect(a.sinConexion).toBe(true)
    expect(a.copiaDe).toBe(T0 - 5 * 60_000)
    // una segunda pantalla con copia más nueva no «rejuvenece» el aviso…
    const b = alServirCopia(a, T0 - 60_000, T0 + 1000)
    expect(b.copiaDe).toBe(T0 - 5 * 60_000)
    // …pero una más vieja sí lo envejece
    const c = alServirCopia(b, T0 - 3 * 3_600_000, T0 + 2000)
    expect(c.copiaDe).toBe(T0 - 3 * 3_600_000)
  })

  it("una respuesta del servidor borra el aviso y el fallo reciente", () => {
    const sin = alServirCopia(INICIAL, T0 - 60_000, T0)
    expect(sin.sinConexion).toBe(true)
    expect(alResponderServidor()).toEqual(INICIAL)
  })

  it("un fallo sin copia no cambia lo que se ve pero cuenta como fallo reciente", () => {
    const f = alFallarSinCopia(INICIAL, T0)
    expect(f.sinConexion).toBe(false)
    expect(f.copiaDe).toBeNull()
    expect(falloReciente(f, T0 + VENTANA_FALLO_MS - 1)).toBe(true)
    expect(falloReciente(f, T0 + VENTANA_FALLO_MS)).toBe(false)
    expect(falloReciente(INICIAL, T0)).toBe(false)
  })
})

describe("describirCopia", () => {
  const ahora = new Date(2026, 9, 24, 15, 40).getTime()

  it("de hace un momento, de hoy, de ayer, o con la fecha", () => {
    expect(describirCopia(ahora - 30_000, ahora)).toBe("de hace un momento")
    expect(describirCopia(new Date(2026, 9, 24, 14, 32).getTime(), ahora)).toBe("de hoy 14:32")
    expect(describirCopia(new Date(2026, 9, 23, 9, 5).getTime(), ahora)).toBe("de ayer 09:05")
    expect(describirCopia(new Date(2026, 9, 21, 9, 5).getTime(), ahora)).toBe("del 21 oct 09:05")
  })
})
