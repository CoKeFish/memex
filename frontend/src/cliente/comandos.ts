// Los comandos del chat: manejar la conversación sin pasar por el asistente. Los atiende el
// servidor (son los mismos del bot de Telegram); acá está lo que la app necesita para ofrecerlos
// al escribir «/» y para saber qué cambiar en pantalla después de cada uno.

export interface Comando {
  /** Como se escribe, sin la barra. */
  nombre: string
  /** Qué hace, en una línea. */
  que: string
  /** Lleva algo después (un título, un número). */
  conDato?: string
}

export const COMANDOS: Comando[] = [
  { nombre: "nuevo", que: "Empezar una conversación nueva", conDato: "título (opcional)" },
  { nombre: "sesiones", que: "Ver las conversaciones anteriores" },
  { nombre: "retomar", que: "Volver a una conversación anterior", conDato: "número o parte del título" },
  { nombre: "titulo", que: "Ver o cambiar el título de esta conversación", conDato: "título" },
  { nombre: "estado", que: "Qué recuerda y qué hay sin confirmar" },
  { nombre: "deshacer", que: "Sacar de la conversación el último intercambio" },
  { nombre: "reintentar", que: "Repetir tu último mensaje" },
  { nombre: "parar", que: "Detener lo que esté haciendo" },
  { nombre: "compactar", que: "Resumir lo conversado para aligerarlo" },
  { nombre: "cancelar", que: "Descartar la última propuesta sin confirmar" },
  { nombre: "ayuda", que: "Cómo usar el asistente" },
]

/** Otros nombres con los que el servidor entiende cada comando. */
const ALIAS: Record<string, string> = {
  nueva: "nuevo",
  new: "nuevo",
  reset: "nuevo",
  conversaciones: "sesiones",
  sessions: "sesiones",
  resume: "retomar",
  título: "titulo",
  title: "titulo",
  status: "estado",
  undo: "deshacer",
  retry: "reintentar",
  stop: "parar",
  compress: "compactar",
  cancel: "cancelar",
  help: "ayuda",
  start: "ayuda",
}

/** `/Nuevo viaje a Lima` → "nuevo"; un texto normal o un `/algo` desconocido → null. */
export function comandoDe(texto: string): string | null {
  const t = texto.trim()
  if (!t.startsWith("/") || t.length < 2) return null
  const nombre = t.slice(1).split(/\s+/, 1)[0].toLowerCase()
  const canon = ALIAS[nombre] ?? nombre
  return COMANDOS.some((c) => c.nombre === canon) ? canon : null
}

/** Los comandos que calzan con lo que se va escribiendo (`/re` → retomar, reintentar). Nada si no
 * se está escribiendo un comando o ya se pasó al dato. */
export function sugerencias(texto: string): Comando[] {
  if (!texto.startsWith("/") || /\s/.test(texto)) return []
  const pre = texto.slice(1).toLowerCase()
  return COMANDOS.filter((c) => c.nombre.startsWith(pre))
}
