// Copia local de lo que el panel lee del servidor (respuestas JSON y adjuntos ya abiertos), para
// que la app muestre lo último que vio cuando no lo alcanza: en el avión, sin datos, con el PC
// apagado. Vive en IndexedDB del WebView o del navegador (cuota grande, guarda Blobs tal cual);
// si no hay IndexedDB (pruebas, modo privado), en memoria mientras dure la pestaña.
//
// La política es simple: cada lectura que responde bien se guarda bajo su ruta; una lectura que
// no llega al servidor devuelve la copia de esa ruta si la hay. Se poda por antigüedad cuando hay
// más entradas que el límite. Nada de esto decide qué mostrar: eso lo hace `lib/api`.

const DB = "memex-copia"
const STORE = "respuestas"
const VERSION = 1

/** Cuántas rutas distintas se conservan (las más viejas se van primero). */
export const LIMITE_ENTRADAS = 300
/** Un adjunto más grande que esto no se guarda (sí se muestra). */
export const LIMITE_BLOB_BYTES = 8_000_000

export interface Copia<T = unknown> {
  clave: string
  /** Cuándo respondió el servidor (ms). */
  en: number
  valor: T
}

export interface Almacen {
  leer(clave: string): Promise<Copia | undefined>
  guardar(copia: Copia): Promise<void>
  listar(): Promise<{ clave: string; en: number }[]>
  borrar(clave: string): Promise<void>
}

/** Qué claves sobran: las más viejas por encima del límite. Pura. */
export function paraPodar(entradas: { clave: string; en: number }[], limite = LIMITE_ENTRADAS): string[] {
  if (entradas.length <= limite) return []
  return [...entradas]
    .sort((a, b) => a.en - b.en)
    .slice(0, entradas.length - limite)
    .map((e) => e.clave)
}

/** ¿Vale la pena guardar este valor? Los adjuntos enormes no. */
export function cabe(valor: unknown): boolean {
  if (typeof Blob !== "undefined" && valor instanceof Blob) return valor.size <= LIMITE_BLOB_BYTES
  return valor !== undefined
}

export class PlazoVencido extends Error {
  constructor(ms: number) {
    super(`sin respuesta del servidor en ${Math.round(ms / 1000)} s`)
    this.name = "PlazoVencido"
  }
}

/** La promesa, o `PlazoVencido` si no se resolvió a tiempo. La petición de fondo sigue su curso
 * (el fetch nativo de Capacitor no siempre honra `AbortSignal`), pero quien espera ya no. */
export function conPlazo<T>(p: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const t = setTimeout(() => reject(new PlazoVencido(ms)), ms)
    p.then(
      (v) => {
        clearTimeout(t)
        resolve(v)
      },
      (e: unknown) => {
        clearTimeout(t)
        reject(e)
      },
    )
  })
}

export function almacenEnMemoria(): Almacen {
  const m = new Map<string, Copia>()
  return {
    leer: async (clave) => m.get(clave),
    guardar: async (copia) => {
      m.set(copia.clave, copia)
    },
    listar: async () => [...m.values()].map((c) => ({ clave: c.clave, en: c.en })),
    borrar: async (clave) => {
      m.delete(clave)
    },
  }
}

function pedir<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error ?? new Error("IndexedDB falló"))
  })
}

export function almacenIndexedDB(): Almacen | null {
  if (typeof indexedDB === "undefined") return null
  let db: Promise<IDBDatabase> | null = null
  const abrir = (): Promise<IDBDatabase> => {
    if (!db) {
      db = new Promise((resolve, reject) => {
        const req = indexedDB.open(DB, VERSION)
        req.onupgradeneeded = () => {
          const s = req.result.createObjectStore(STORE, { keyPath: "clave" })
          s.createIndex("en", "en")
        }
        req.onsuccess = () => resolve(req.result)
        req.onerror = () => reject(req.error ?? new Error("no se pudo abrir IndexedDB"))
        req.onblocked = () => reject(new Error("IndexedDB bloqueada"))
      })
      db.catch(() => {
        db = null
      })
    }
    return db
  }
  const tx = async (modo: IDBTransactionMode) => (await abrir()).transaction(STORE, modo).objectStore(STORE)
  return {
    leer: async (clave) => (await pedir((await tx("readonly")).get(clave))) as Copia | undefined,
    guardar: async (copia) => {
      await pedir((await tx("readwrite")).put(copia))
    },
    listar: async () => {
      const todas = (await pedir((await tx("readonly")).getAll())) as Copia[]
      return todas.map((c) => ({ clave: c.clave, en: c.en }))
    },
    borrar: async (clave) => {
      await pedir((await tx("readwrite")).delete(clave))
    },
  }
}

export class Copias {
  private guardadas = 0
  private readonly almacen: Almacen
  private readonly limite: number

  constructor(almacen: Almacen, limite = LIMITE_ENTRADAS) {
    this.almacen = almacen
    this.limite = limite
  }

  async leer<T>(clave: string): Promise<Copia<T> | undefined> {
    try {
      return (await this.almacen.leer(clave)) as Copia<T> | undefined
    } catch {
      return undefined
    }
  }

  /** Guarda sin estorbar: un fallo del almacén (cuota, modo privado) no afecta la lectura. */
  async guardar(clave: string, valor: unknown, en = Date.now()): Promise<void> {
    if (!cabe(valor)) return
    try {
      await this.almacen.guardar({ clave, en, valor })
      // La poda es barata, pero no hace falta en cada escritura.
      if (++this.guardadas % 25 === 0) await this.podar()
    } catch {
      // sin copia esta vez; la próxima lectura lo vuelve a intentar
    }
  }

  async podar(): Promise<void> {
    const sobran = paraPodar(await this.almacen.listar(), this.limite)
    for (const clave of sobran) await this.almacen.borrar(clave)
  }
}

export const copias = new Copias(almacenIndexedDB() ?? almacenEnMemoria())
