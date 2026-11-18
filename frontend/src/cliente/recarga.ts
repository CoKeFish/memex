// Contexto de recarga del cliente de uso diario: el marco lo sube cuando algo cambió (se anotó una
// tarea o un evento) y cada página lo pone en las dependencias de su carga.
import { createContext, useContext } from "react"

export interface Recarga {
  /** Sube cada vez que algo cambió desde el marco (p. ej. se anotó algo): las páginas lo ponen en
   * sus dependencias de carga. */
  version: number
  recargar: () => void
  /** Abre la hoja «Anotar» del marco desde cualquier página. */
  anotar: () => void
}

export const RecargaCtx = createContext<Recarga>({ version: 0, recargar: () => {}, anotar: () => {} })

export function useRecarga(): Recarga {
  return useContext(RecargaCtx)
}
