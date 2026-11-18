// Errores de llamadas a la IA, para quien no vive en los logs: qué pasó en palabras, y cuáles
// siguen vigentes. Un panel que lista «truncated (length)» de hace tres semanas —ya reintentado y
// resuelto— solo asusta: el texto crudo queda para el tooltip y lo resuelto no se lista.

export interface CallLike {
  id: number
  createdAt: string
  status: string
  errorMessage: string | null
  inboxId: number | null
}

const PATTERNS: [RegExp, string][] = [
  [/truncated \(length\)/i, "La respuesta se cortó por larga; se reintenta sola en partes más chicas."],
  [/truncated/i, "La respuesta llegó incompleta; se reintenta sola."],
  [/empty content/i, "El modelo no respondió nada; se reintenta sola."],
  [/timeout|timed out/i, "El modelo tardó demasiado y se cortó la espera; se reintenta sola."],
  [/network error|connection/i, "No hubo conexión con el proveedor del modelo; se reintenta sola."],
  [/quota|insufficient|402|saldo/i, "Se acabó el saldo o la cuota del proveedor del modelo."],
  [/429|rate limit/i, "El proveedor pidió bajar el ritmo; se reintenta sola."],
  [/error 400|client error 400/i, "El proveedor rechazó el pedido (suele ser el filtro de contenido)."],
  [/error 5\d\d|server error/i, "El proveedor del modelo falló; se reintenta sola."],
]

/** El error en una frase llana. Si no se reconoce, el texto original (mejor crudo que inventado). */
export function humanLlmError(message: string | null): string {
  if (!message) return "Falló sin dejar mensaje."
  for (const [re, text] of PATTERNS) if (re.test(message)) return text
  return message
}

/**
 * Las llamadas con error que NADIE resolvió después: se descartan las de un mensaje que más tarde
 * tuvo una llamada exitosa (el reintento funcionó). Un error sin mensaje asociado (una ventana de
 * varios) no se puede emparejar, así que se queda. `calls` puede venir en cualquier orden.
 */
export function unresolvedErrors<T extends CallLike>(calls: T[]): T[] {
  const lastOk = new Map<number, string>()
  for (const c of calls) {
    if (c.status !== "ok" || c.inboxId === null) continue
    const prev = lastOk.get(c.inboxId)
    if (prev === undefined || c.createdAt > prev) lastOk.set(c.inboxId, c.createdAt)
  }
  return calls.filter((c) => {
    if (c.status !== "error") return false
    if (c.inboxId === null) return true
    const ok = lastOk.get(c.inboxId)
    return ok === undefined || ok < c.createdAt
  })
}
