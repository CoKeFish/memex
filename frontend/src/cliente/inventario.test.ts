import { describe, expect, it } from "vitest"
import {
  conAjustes,
  conEstado,
  contextoInventario,
  cosasDe,
  errorDeEstados,
  fechaLegible,
  leerNumero,
  listaDeCompras,
  numero,
  partirNombres,
  porQue,
  resumen,
  type Ajuste,
  type Coleccion,
  type Cosa,
} from "./inventario"

// Colecciones con propósitos distintos: lo general no sabe cómo se llaman sus estados, solo cuáles
// mandan a comprar. Dos llevan compras, una es un registro y otra es una lista sin estados.
const COCINA: Coleccion = {
  id: 1,
  nombre: "Cocina",
  estados: [
    { id: 10, nombre: "Hay", comprar: false },
    { id: 11, nombre: "Queda poco", comprar: true },
    { id: 12, nombre: "Falta", comprar: true },
  ],
  campos: [{ nombre: "marca", tipo: "texto" }],
  compras: true,
}
const ARMARIO: Coleccion = {
  id: 2,
  nombre: "Armario",
  estados: [
    { id: 20, nombre: "Bien", comprar: false },
    { id: 21, nombre: "Gastada", comprar: false },
    { id: 22, nombre: "Para reemplazar", comprar: true },
  ],
  campos: [
    { nombre: "talla", tipo: "texto" },
    { nombre: "color", tipo: "texto" },
  ],
  compras: true,
}
const LIBROS: Coleccion = {
  id: 3,
  nombre: "Libros",
  estados: [
    { id: 30, nombre: "Por leer", comprar: false },
    { id: 31, nombre: "Leído", comprar: false },
  ],
  campos: [
    { nombre: "autor", tipo: "texto" },
    { nombre: "leído el", tipo: "fecha" },
  ],
  compras: false,
}
const VISTAS: Coleccion = { id: 4, nombre: "Películas vistas", estados: [], campos: [], compras: false }
const COLECCIONES = [ARMARIO, COCINA, LIBROS, VISTAS]

let serie = 0
/** Una cosa de una colección, en el estado que se diga (por nombre) o en el de partida; sin estado
 * si la colección no tiene. */
function cosa(nombre: string, col: Coleccion = COCINA, estado?: string, mas: Partial<Cosa> = {}): Cosa {
  serie += 1
  const e = col.estados.find((x) => x.nombre === estado) ?? col.estados[0] ?? null
  return {
    id: serie,
    nombre,
    coleccionId: col.id,
    coleccion: col.nombre,
    estadoId: e?.id ?? null,
    estado: e?.nombre ?? null,
    comprar: e?.comprar ?? false,
    cantidad: null,
    unidad: "",
    minimo: null,
    duraDias: null,
    dura: null,
    duraOrigen: null,
    seAcaba: null,
    motivo: e?.comprar ? "estado" : null,
    repuesto: null,
    detalle: {},
    nota: "",
    ...mas,
  }
}

const nombres = (cs: Cosa[]) => cs.map((c) => c.nombre)

describe("Colecciones", () => {
  it("arma la lista de compras con los estados de cada colección", () => {
    const cosas = [
      cosa("Sal"),
      cosa("zanahoria", COCINA, "Queda poco"),
      cosa("Café", COCINA, undefined, { motivo: "por_acabarse", seAcaba: "2026-03-12" }),
      cosa("Arroz", COCINA, "Falta"),
      cosa("Tenis", ARMARIO, "Para reemplazar"),
      cosa("Camisa", ARMARIO, "Gastada"),
      cosa("Rayuela", LIBROS, "Leído"),
      cosa("Paprika", VISTAS),
      cosa("Huevos", COCINA, undefined, { motivo: "cantidad", cantidad: 2, minimo: 6 }),
      cosa("Aceite", COCINA, undefined, { motivo: "por_acabarse", seAcaba: "2026-03-11" }),
      cosa("Ajo", COCINA, "Queda poco"),
    ]
    // Lo que su estado manda a comprar (el estado más avanzado de su colección antes), después lo
    // que bajó al punto de aviso, después lo que está por acabarse. Los libros y las películas no
    // entran: sus colecciones no llevan compras.
    expect(nombres(listaDeCompras(cosas, COLECCIONES))).toEqual([
      "Arroz",
      "Tenis",
      "Ajo",
      "zanahoria",
      "Huevos",
      "Aceite",
      "Café",
    ])
    // La lista original no se reordena.
    expect(cosas[0].nombre).toBe("Sal")
  })

  it("separa las cosas de cada colección, por nombre", () => {
    const cosas = [cosa("Sal"), cosa("Medias", ARMARIO), cosa("ácido cítrico"), cosa("Arroz")]
    expect(nombres(cosasDe(cosas, COCINA.id))).toEqual(["ácido cítrico", "Arroz", "Sal"])
    expect(nombres(cosasDe(cosas, ARMARIO.id))).toEqual(["Medias"])
    expect(cosasDe(cosas, 99)).toEqual([])
  })

  it("al tocar el estado la cosa cambia sin esperar al servidor", () => {
    const tenis = cosa("Tenis", ARMARIO)
    expect(conEstado(tenis, ARMARIO.estados[2])).toMatchObject({
      estadoId: 22,
      estado: "Para reemplazar",
      comprar: true,
      motivo: "estado",
    })
    expect(conEstado(tenis, ARMARIO.estados[1])).toMatchObject({ estado: "Gastada", comprar: false, motivo: null })
    // Si lleva la cuenta y está en el punto de aviso, sigue en la lista aunque el estado no lo pida.
    const huevos = cosa("Huevos", COCINA, "Falta", { cantidad: 2, minimo: 6 })
    expect(conEstado(huevos, COCINA.estados[0])).toMatchObject({ estado: "Hay", motivo: "cantidad" })
    // En un registro, «ya lo leí» es solo un cambio de estado; una cosa sin estado recibe el suyo.
    expect(conEstado(cosa("Rayuela", LIBROS), LIBROS.estados[1])).toMatchObject({ estado: "Leído", motivo: null })
    const peli = cosa("Paprika", VISTAS)
    expect([peli.estadoId, peli.estado]).toEqual([null, null])
    expect(conEstado(peli, LIBROS.estados[1])).toMatchObject({ estadoId: 31, estado: "Leído" })
  })

  it("muestra los cambios de la pantalla hasta que una carga posterior los trae", () => {
    const sal = cosa("Sal")
    const arroz = cosa("Arroz")
    const cargadas = [sal, arroz]
    const pilas = cosa("Pilas")
    const ajustes = new Map<number, Ajuste>([
      [sal.id, { cosa: conEstado(sal, COCINA.estados[2]), sello: 2 }], // confirmado, 2.ª escritura
      [arroz.id, { cosa: null, sello: Infinity }], // borrado, sin confirmar
      [pilas.id, { cosa: pilas, sello: 1 }], // recién anotada
    ])
    // Una carga pedida antes de cualquier escritura: todo lo de la pantalla va encima.
    expect(conAjustes(cargadas, ajustes, 0).map((c) => [c.nombre, c.estado])).toEqual([
      ["Sal", "Falta"],
      ["Pilas", "Hay"],
    ])
    // Pedida después de la primera escritura: ya trae las pilas; lo demás sigue encima.
    expect(nombres(conAjustes([...cargadas, pilas], ajustes, 1))).toEqual(["Sal", "Pilas"])
    // Pedida después de la segunda: manda lo del servidor, salvo lo que no ha contestado.
    expect(conAjustes(cargadas, ajustes, 2).map((c) => [c.nombre, c.estado])).toEqual([["Sal", "Hay"]])
    expect(conAjustes(cargadas, new Map(), 0)).toBe(cargadas)
  })

  it("revisa los estados de una colección antes de guardarlos", () => {
    // Una colección puede no tener estados: es una lista.
    expect(errorDeEstados([])).toBeNull()
    expect(errorDeEstados([{ nombre: "Leído", comprar: false }])).toBeNull()
    expect(
      errorDeEstados([
        { nombre: "Bien", comprar: false },
        { nombre: "Para reemplazar", comprar: true },
      ]),
    ).toBeNull()
    expect(errorDeEstados([{ nombre: "  ", comprar: false }])).toMatch(/sin nombre/)
    expect(
      errorDeEstados([
        { nombre: "Bien", comprar: false },
        { nombre: " bien ", comprar: true },
      ]),
    ).toMatch(/mismo nombre/)
    // El de partida es donde queda lo recién comprado: no puede mandar a comprar.
    expect(errorDeEstados([{ nombre: "Falta", comprar: true }])).toMatch(/de partida/)
  })

  it("parte lo escrito en cosas separadas, sin vacías ni repetidas", () => {
    expect(partirNombres("arroz,  pasta ;Aceite de  oliva\nsal, , Arroz")).toEqual([
      "arroz",
      "pasta",
      "Aceite de oliva",
      "sal",
    ])
    expect(partirNombres("  ,; ")).toEqual([])
    expect(partirNombres("Papel higiénico")).toEqual(["Papel higiénico"])
  })

  it("lee y escribe números con coma", () => {
    expect(numero(2)).toBe("2")
    expect(numero(1.5)).toBe("1,5")
    expect(numero(0.333)).toBe("0,33")
    expect(leerNumero(" 1,5 ")).toBe(1.5)
    expect(leerNumero("2")).toBe(2)
    expect(leerNumero("")).toBeNull()
    expect(leerNumero("dos")).toBeNaN()
    expect(leerNumero("-1")).toBeNaN()
  })

  it("dice por qué toca comprar, con las palabras de la colección", () => {
    const hoy = "2026-03-10"
    expect(porQue(cosa("Tenis", ARMARIO, "Para reemplazar"), hoy)).toEqual({ texto: "Para reemplazar", tono: "firme" })
    expect(porQue(cosa("Arroz", COCINA, "Falta"), hoy)).toEqual({ texto: "Falta", tono: "firme" })
    const huevos = cosa("Huevos", COCINA, undefined, { motivo: "cantidad", cantidad: 2, unidad: "unidades" })
    expect(porQue(huevos, hoy)).toEqual({ texto: "Quedan 2 unidades", tono: "firme" })
    expect(porQue({ ...huevos, cantidad: 1, unidad: "unidad" }, hoy)?.texto).toBe("Queda 1 unidad")
    expect(porQue({ ...huevos, cantidad: 0 }, hoy)?.texto).toBe("No queda")
    const cafe = (seAcaba: string) => cosa("Café", COCINA, undefined, { motivo: "por_acabarse", seAcaba })
    expect(porQue(cafe("2026-03-08"), hoy)).toEqual({ texto: "Ya debió acabarse", tono: "estimado" })
    expect(porQue(cafe("2026-03-10"), hoy)?.texto).toBe("Se acabaría hoy")
    expect(porQue(cafe("2026-03-11"), hoy)?.texto).toBe("Se acabaría mañana")
    expect(porQue(cafe("2026-03-13"), hoy)?.texto).toBe("Se acabaría en 3 días")
    expect(porQue(cosa("Sal"), hoy)).toBeNull()
    expect(porQue(cosa("Rayuela", LIBROS, "Leído"), hoy)).toBeNull()
  })

  it("resume lo que se sabe de una cosa en una línea", () => {
    expect(resumen(cosa("Sal"))).toBe("")
    expect(
      resumen(
        cosa("Arroz", COCINA, undefined, {
          cantidad: 1.5,
          unidad: "kg",
          detalle: { marca: "X" },
          dura: 30,
          nota: "integral",
        }),
      ),
    ).toBe("1,5 kg · marca: X · dura unos 30 días · integral")
    expect(resumen(cosa("Rayuela", LIBROS, "Leído", { detalle: { autor: "Julio Cortázar" } }))).toBe(
      "autor: Julio Cortázar",
    )
  })

  it("muestra los campos de fecha como fecha", () => {
    const hoy = "2026-11-15"
    expect(fechaLegible("2026-11-02", hoy)).toBe("2 nov")
    expect(fechaLegible("2025-03-09", hoy)).toBe("9 mar 2025") // otro año: se dice
    expect(fechaLegible("pronto", hoy)).toBe("pronto") // lo que no es fecha queda como está
    const libro = cosa("Rayuela", LIBROS, "Leído", {
      detalle: { autor: "Julio Cortázar", "leído el": "2026-11-02" },
    })
    // Con los campos de su colección, la fecha se lee; sin ellos, queda como se guardó.
    expect(resumen(libro, LIBROS.campos, hoy)).toBe("autor: Julio Cortázar · leído el: 2 nov")
    expect(resumen(libro)).toBe("autor: Julio Cortázar · leído el: 2026-11-02")
  })

  it("le cuenta al asistente lo que se ve y lo que la colección acepta", () => {
    const tenis = cosa("Tenis", ARMARIO, "Para reemplazar")
    const camisa = cosa("Camisa", ARMARIO, "Gastada")
    expect(contextoInventario([camisa, tenis], ARMARIO)).toBe(
      [
        "las colecciones (memex inventario), en la colección «Armario».",
        "Estados de esta colección: Bien, Gastada, Para reemplazar (manda a comprar).",
        "Campos de esta colección: talla, color.",
        "Cosas que se ven:",
        `- «Camisa» (cosa ${camisa.id}, colección Armario): Gastada`,
        `- «Tenis» (cosa ${tenis.id}, colección Armario): Para reemplazar`,
      ].join("\n"),
    )
    // Los campos de fecha le dicen al asistente cómo va el valor.
    expect(contextoInventario([], LIBROS)).toBe(
      [
        "las colecciones (memex inventario), en la colección «Libros».",
        "Estados de esta colección: Por leer, Leído.",
        "Campos de esta colección: autor, leído el (fecha, AAAA-MM-DD).",
        "No hay cosas a la vista.",
      ].join("\n"),
    )
    // Una lista sin estados ni campos: las cosas van sin estado.
    const peli = cosa("Paprika", VISTAS)
    expect(contextoInventario([peli], VISTAS)).toBe(
      [
        "las colecciones (memex inventario), en la colección «Películas vistas».",
        "Esta colección no tiene estados.",
        "Cosas que se ven:",
        `- «Paprika» (cosa ${peli.id}, colección Películas vistas)`,
      ].join("\n"),
    )
    expect(contextoInventario([], null)).toBe(
      "las colecciones (memex inventario), en la lista de compras.\nNo hay cosas a la vista.",
    )
  })
})
