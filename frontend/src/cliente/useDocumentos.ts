// Los mensajes de donde salió algo (un evento, una tarea, un asunto), con sus códigos, enlaces y
// adjuntos. Lo usan «Documentos» y el resumen.
import { useEffect, useState } from "react"
import { fetchDocumentos, type DocCodigo, type DocRelacionado } from "./datos"

/** Los mensajes de algo (por sus ids). `titulo` = el nombre de ese algo, para elegir sus enlaces
 * dentro de un boletín. */
export function useDocumentos(ids: number[], titulo?: string) {
  const [docs, setDocs] = useState<DocRelacionado[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  // Por contenido: quien llama arma la lista de ids en cada render.
  const clave = ids.join(",")
  useEffect(() => {
    let vivo = true
    fetchDocumentos(clave ? clave.split(",").map(Number) : [], titulo).then(
      (d) => vivo && setDocs(d),
      (e: unknown) => vivo && setError(e instanceof Error ? e.message : String(e)),
    )
    return () => {
      vivo = false
    }
  }, [clave, titulo, version])
  return { docs, error, recargar: () => setVersion((v) => v + 1) }
}

/** Los códigos de todos los mensajes, sin repetir. */
export function codigosDe(docs: DocRelacionado[] | null): DocCodigo[] {
  const out: DocCodigo[] = []
  for (const d of docs ?? []) for (const c of d.codigos) if (!out.some((o) => o.valor === c.valor)) out.push(c)
  return out
}
