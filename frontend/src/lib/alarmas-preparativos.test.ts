import { describe, expect, it } from "vitest"
import { avisosDePreparativos, preparativosDeAviso } from "./alarmas-preparativos"
import type { Preparativo } from "./preparativos"

const PLAZA = { lat: 4.6575, lng: -74.0937, nombre: "Plaza Claro", direccion: "" }

function prep(
  id: string,
  texto: string,
  avisarEn: string,
  extra: { estado?: Preparativo["estado"]; para?: Partial<Preparativo["para"]> } = {},
): Preparativo {
  return {
    id,
    texto,
    momento: "noche_antes",
    avisarEn,
    origen: "regla",
    estado: extra.estado ?? "pendiente",
    para: { tipo: "evento", id: 1, titulo: "Hackatón", dia: "2026-10-21", hora: "07:45", ...extra.para },
  }
}

const AHORA = Date.parse("2026-10-20T12:00:00-05:00")

describe("avisosDePreparativos", () => {
  it("un aviso por hora con la lista y los atajos para ir; sin lo listo ni lo que ya pasó", () => {
    const items = [
      prep("a", "Cargar el portátil", "2026-10-20T21:00:00-05:00", { para: { destino: PLAZA } }),
      prep("b", "Llevar la cédula", "2026-10-20T21:00:00-05:00", { para: { destino: PLAZA } }),
      prep("c", "Ya hecho", "2026-10-20T21:00:00-05:00", { estado: "listo" }),
      prep("e", "Ya pasó", "2026-10-20T07:00:00-05:00"),
    ]
    const [aviso, ...resto] = avisosDePreparativos(items, AHORA)
    expect(resto).toEqual([])
    expect(aviso.titulo).toBe("Hackatón")
    expect(aviso.cuerpo).toBe("mañana a las 07:45")
    expect(aviso.items).toEqual(["Cargar el portátil", "Llevar la cédula"])
    expect(aviso.acciones.map((a) => a.texto)).toEqual(["Pedir Uber a Plaza Claro", "Ver la ruta"])
    expect(aviso.acciones[0].url).toContain("m.uber.com/ul/?action=setPickup")
  })

  it("varias cosas a la misma hora: cada una dice para qué es; sin lugar no hay atajos", () => {
    const items = [
      prep("a", "Cargar la tablet", "2026-10-20T21:00:00-05:00"),
      prep("b", "Imprimir la guía", "2026-10-20T21:00:00-05:00", { para: { id: 2, titulo: "Clase" } }),
    ]
    const [aviso] = avisosDePreparativos(items, AHORA)
    expect(aviso.titulo).toBe("2 cosas para preparar")
    expect(aviso.items).toEqual(["Cargar la tablet (Hackatón)", "Imprimir la guía (Clase)"])
    expect(aviso.acciones).toEqual([])
  })

  it("«Listo» en el aviso cubre los pendientes de esa hora", () => {
    const items = [
      prep("a", "Cargar el portátil", "2026-10-20T21:00:00-05:00"),
      prep("d", "Revisar batería", "2026-10-21T06:00:00-05:00"),
    ]
    const [primero] = avisosDePreparativos(items, AHORA)
    expect(preparativosDeAviso(primero.id, items).map((p) => p.id)).toEqual(["a"])
    expect(preparativosDeAviso("prueba", items)).toEqual([])
  })
})
