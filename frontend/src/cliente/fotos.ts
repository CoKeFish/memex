// Preparar una foto para mandársela al asistente: achicarla a un lado máximo razonable y dejarla
// derecha. No se comprime de más: la letra chica de un documento tiene que seguir leyéndose (las
// fotos que Telegram achica a 1280 px ya le cuestan al lector).

/** Cuántas fotos entran en un mensaje (el mismo tope del servidor). */
export const MAX_FOTOS = 10
/** Lado más largo, en píxeles, con el que se manda una foto. */
export const LADO_MAX = 2000

/** Las medidas con las que se manda una foto de `ancho`×`alto`: nunca se agranda. */
export function medidas(ancho: number, alto: number, max = LADO_MAX): { ancho: number; alto: number } {
  const lado = Math.max(ancho, alto)
  if (lado <= max || lado === 0) return { ancho, alto }
  const f = max / lado
  return { ancho: Math.round(ancho * f), alto: Math.round(alto * f) }
}

/** La foto lista para subir: JPEG, derecha (según lo que anotó la cámara) y a lo sumo de
 * `LADO_MAX`. Si el navegador no puede decodificarla, va tal cual. */
export async function prepararFoto(archivo: Blob): Promise<Blob> {
  try {
    const bitmap = await createImageBitmap(archivo, { imageOrientation: "from-image" })
    const { ancho, alto } = medidas(bitmap.width, bitmap.height)
    const lienzo = document.createElement("canvas")
    lienzo.width = ancho
    lienzo.height = alto
    const ctx = lienzo.getContext("2d")
    if (!ctx) return archivo
    ctx.drawImage(bitmap, 0, 0, ancho, alto)
    bitmap.close()
    const blob = await new Promise<Blob | null>((ok) => lienzo.toBlob(ok, "image/jpeg", 0.88))
    return blob ?? archivo
  } catch {
    return archivo
  }
}
