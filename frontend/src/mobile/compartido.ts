// Lo que otra app le comparte a memex desde el menú Compartir de Android (un enlace, un texto
// seleccionado). Lo nativo (plugin `Compartido`, en android/…/compartir) recibe el envío y lo
// retiene hasta que la app lo toma; si la app ya estaba abierta, además avisa con un evento.
import { registerPlugin, type PluginListenerHandle } from "@capacitor/core"
import { isNative } from "@/lib/native"

export interface TextoCompartido {
  texto: string
  /** El asunto que mandó la app de origen (suele ser el título de la página). */
  titulo: string
}

interface CompartidoPlugin {
  tomar(): Promise<{ texto?: string; titulo?: string }>
  addListener(evento: "compartido", fn: () => void): Promise<PluginListenerHandle>
}

const Nativo = registerPlugin<CompartidoPlugin>("Compartido")

/** Lo que haya pendiente de recibir, una sola vez (tomarlo lo vacía). */
export async function tomarCompartido(): Promise<TextoCompartido | null> {
  if (!isNative()) return null
  const r = await Nativo.tomar()
  const texto = (r.texto ?? "").trim()
  const titulo = (r.titulo ?? "").trim()
  return texto || titulo ? { texto, titulo } : null
}

/** Avisa cada vez que llega algo compartido con la app ya abierta. Devuelve cómo dejar de oír. */
export function alCompartir(fn: () => void): () => void {
  if (!isNative()) return () => {}
  const oyente = Nativo.addListener("compartido", fn)
  return () => void oyente.then((h) => h.remove())
}
