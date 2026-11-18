import { describe, expect, it } from "vitest"
import { destinoDeEvento, enlaceUber } from "./uber"

describe("Uber", () => {
  it("arma el enlace con el destino puesto y el origen en la ubicación actual", () => {
    const url = enlaceUber({
      lat: 4.6097102,
      lng: -74.081749,
      nombre: "Sede Centro",
      direccion: "Carrera 1 # 2-3, Bogotá",
    })
    expect(url.startsWith("https://m.uber.com/ul/?action=setPickup&pickup=my_location")).toBe(true)
    expect(url).toContain("dropoff[latitude]=4.609710")
    expect(url).toContain("dropoff[longitude]=-74.081749")
    expect(url).toContain("dropoff[nickname]=Sede%20Centro")
    expect(url).toContain("dropoff[formatted_address]=Carrera%201%20%23%202-3%2C%20Bogot%C3%A1")
  })
  it("solo con un lugar exacto (con coordenadas)", () => {
    const base = { placeName: "Sede", placeAddress: null, location: "", title: "Clase" }
    expect(destinoDeEvento({ ...base, placeLat: null, placeLng: null })).toBeNull()
    expect(destinoDeEvento({ ...base, placeLat: 4.6, placeLng: -74.08 })).toEqual({
      lat: 4.6,
      lng: -74.08,
      nombre: "Sede",
      direccion: "",
    })
  })
})
