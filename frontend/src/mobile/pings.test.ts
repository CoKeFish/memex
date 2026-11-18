import { describe, expect, it } from "vitest"
import {
  BATCH_SIZE,
  CADENCE_KEY,
  DEFAULT_CADENCE,
  FLUSH_INTERVAL_MS,
  PingQueue,
  QUEUE_KEY,
  QUEUE_MAX,
  decideAccept,
  haversineM,
  normalizeCadence,
  readCadence,
  shouldFlush,
  toPing,
  writeCadence,
  type WatcherLocation,
} from "./pings"

function loc(over: Partial<WatcherLocation> = {}): WatcherLocation {
  return {
    latitude: 4.64,
    longitude: -74.07,
    accuracy: 12,
    altitude: 2600,
    altitudeAccuracy: 5,
    simulated: false,
    bearing: 90,
    speed: 1.2,
    time: Date.UTC(2026, 9, 15, 14, 30, 0),
    ...over,
  }
}

class MemoryStorage {
  data = new Map<string, string>()
  getItem(k: string): string | null {
    return this.data.get(k) ?? null
  }
  setItem(k: string, v: string): void {
    this.data.set(k, v)
  }
}

describe("toPing", () => {
  it("convierte la lectura al contrato de la API con el instante tz-aware", () => {
    const p = toPing(loc())
    expect(p).toMatchObject({
      captured_at: "2026-10-15T14:30:00.000Z",
      lat: 4.64,
      lng: -74.07,
      accuracy_m: 12,
      altitude_m: 2600,
      heading: 90,
      speed_mps: 1.2,
      source: "device",
    })
    expect(p.metadata).toEqual({ app: "android", altitude_accuracy_m: 5, tz: expect.any(String) })
    expect(String(p.metadata.tz)).toMatch(/^[A-Za-z_]+(\/[A-Za-z_+-]+)*$|^UTC$|^Etc\//)
  })

  it("sin hora usa ahora; rumbo/velocidad fuera de rango van en null; marca lo simulado", () => {
    const now = Date.UTC(2026, 9, 15, 15, 0, 0)
    const p = toPing(loc({ time: null, bearing: -1, speed: -3, simulated: true, altitudeAccuracy: null }), now)
    expect(p.captured_at).toBe("2026-10-15T15:00:00.000Z")
    expect(p.heading).toBeNull()
    expect(p.speed_mps).toBeNull()
    expect(p.metadata).toEqual({ app: "android", simulated: true, tz: expect.any(String) })
  })
})

describe("PingQueue", () => {
  it("persiste, entrega en orden y solo descarta lo confirmado", () => {
    const storage = new MemoryStorage()
    const q = new PingQueue(storage)
    q.push(toPing(loc({ time: 1 })))
    q.push(toPing(loc({ time: 2 })))
    q.push(toPing(loc({ time: 3 })))
    expect(q.size).toBe(3)
    expect(q.peek(2).map((p) => p.captured_at)).toEqual([
      "1970-01-01T00:00:00.001Z",
      "1970-01-01T00:00:00.002Z",
    ])
    q.drop(2)
    expect(q.size).toBe(1)

    const again = new PingQueue(storage) // la app se cerró y volvió
    expect(again.size).toBe(1)
    expect(again.peek()[0].captured_at).toBe("1970-01-01T00:00:00.003Z")
  })

  it("con tope: lo más viejo se cae; sin storage o con basura arranca vacía", () => {
    const q = new PingQueue(null)
    for (let i = 0; i < QUEUE_MAX + 5; i++) q.push(toPing(loc({ time: i })))
    expect(q.size).toBe(QUEUE_MAX)
    expect(q.peek(1)[0].captured_at).toBe(new Date(5).toISOString())

    const storage = new MemoryStorage()
    storage.setItem(QUEUE_KEY, "{no es una lista")
    expect(new PingQueue(storage).size).toBe(0)
  })
})

describe("cadencia", () => {
  const cfg = { stillIntervalS: 600, movingIntervalS: 20, movingDistanceM: 30 }
  const t0 = Date.UTC(2026, 9, 15, 14, 0, 0)
  // ~0.00027° de latitud ≈ 30 m; 0.001° ≈ 111 m.
  const at = (dLat: number, s: number, accuracy = 10) =>
    toPing(loc({ latitude: 4.64 + dLat, time: t0 + s * 1000, accuracy }))

  it("haversine: 0.001° de latitud ≈ 111 m", () => {
    expect(haversineM(4.64, -74.07, 4.641, -74.07)).toBeCloseTo(111.2, 0)
    expect(haversineM(4.64, -74.07, 4.64, -74.07)).toBe(0)
  })

  it("el primer punto siempre entra", () => {
    expect(decideAccept(null, at(0, 0), cfg)).toBe("inicio")
  })

  it("en movimiento: entra si avanzó ≥ 30 m y pasaron ≥ 20 s desde el último REGISTRADO", () => {
    const prev = at(0, 0)
    expect(decideAccept(prev, at(0.001, 25), cfg)).toBe("movimiento")
    expect(decideAccept(prev, at(0.001, 10), cfg)).toBeNull() // avanzó pero muy seguido
    expect(decideAccept(prev, at(0.0001, 25), cfg)).toBeNull() // 11 m: no se movió
  })

  it("la imprecisión del GPS no cuenta como viaje", () => {
    const prev = at(0, 0)
    expect(decideAccept(prev, at(0.0005, 25, 80), cfg)).toBeNull() // 55 m con ±80 m
    expect(decideAccept(prev, at(0.0005, 25, 20), cfg)).toBe("movimiento") // 55 m con ±20 m
  })

  it("quieto: la misma posición entra solo cuando pasó el intervalo de quieto", () => {
    const prev = at(0, 0)
    expect(decideAccept(prev, at(0, 599), cfg)).toBeNull()
    expect(decideAccept(prev, at(0, 600), cfg)).toBe("quieto")
    expect(decideAccept(prev, at(0, -5), cfg)).toBeNull() // llegó desordenado
  })

  it("la configuración se acota a rangos sensatos y se guarda", () => {
    expect(normalizeCadence(null)).toEqual(DEFAULT_CADENCE)
    expect(normalizeCadence({ stillIntervalS: 5, movingIntervalS: 9999, movingDistanceM: Number.NaN })).toEqual({
      stillIntervalS: 60,
      movingIntervalS: 600,
      movingDistanceM: 30,
    })
    const storage = new MemoryStorage()
    writeCadence(storage, { stillIntervalS: 300, movingIntervalS: 15, movingDistanceM: 50 })
    expect(readCadence(storage)).toEqual({ stillIntervalS: 300, movingIntervalS: 15, movingDistanceM: 50 })
    storage.setItem(CADENCE_KEY, "basura")
    expect(readCadence(storage)).toEqual(DEFAULT_CADENCE)
    expect(readCadence(null)).toEqual(DEFAULT_CADENCE)
  })
})

describe("shouldFlush", () => {
  it("nada pendiente → no; primer intento → sí; luego espera el intervalo salvo lote lleno", () => {
    expect(shouldFlush(0, null, 1000)).toBe(false)
    expect(shouldFlush(1, null, 1000)).toBe(true)
    expect(shouldFlush(1, 1000, 1000 + FLUSH_INTERVAL_MS - 1)).toBe(false)
    expect(shouldFlush(1, 1000, 1000 + FLUSH_INTERVAL_MS)).toBe(true)
    expect(shouldFlush(BATCH_SIZE, 1000, 1001)).toBe(true)
  })
})
