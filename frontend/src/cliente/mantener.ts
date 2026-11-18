// Toque largo sobre una fila del cliente (o clic derecho en el PC): abre su menú contextual. Y el
// clic sobre la fila misma (no sobre uno de sus botones), que abre su resumen.
import { useRef } from "react"

const MANTENER_MS = 480

/** Controles dentro de una fila: un clic ahí es del control, no de la fila. `data-quieto` marca un
 * panel desplegado (el programa, cómo llegar) que tampoco es «la fila». */
const CONTROL = "a, button, input, select, textarea, label, [role='button'], [data-quieto]"

/** El evento nació dentro de la fila. Las hojas de una fila (su resumen, su menú) se pintan fuera
 * de ella, pero React hace subir sus eventos por el árbol de componentes: sin esto, mantener
 * apretado un botón de la hoja contaría como toque largo sobre la fila y se tragaría el clic. */
function enLaFila(e: React.SyntheticEvent): boolean {
  return e.target instanceof Node && e.currentTarget.contains(e.target)
}

/** Un clic sobre la fila misma: dentro de ella y no sobre un control suyo. Sirve para que toda la
 * fila responda (la hora, el lugar, los márgenes), no solo el renglón del nombre. */
export function esToqueEnFila(e: React.MouseEvent): boolean {
  if (!enLaFila(e)) return false
  const control = (e.target as Element).closest?.(CONTROL)
  return !control || control === e.currentTarget || !e.currentTarget.contains(control)
}

/** Toque largo (o clic derecho) sobre una fila: abre su menú. El clic que sigue al toque largo
 * no navega ni marca nada. */
export function useMantener(abrir: () => void) {
  const timer = useRef<number | null>(null)
  const inicio = useRef<{ x: number; y: number } | null>(null)
  const disparo = useRef(false)
  const cancelar = () => {
    if (timer.current != null) window.clearTimeout(timer.current)
    timer.current = null
  }
  return {
    onPointerDown: (e: React.PointerEvent) => {
      if (!enLaFila(e)) return
      if (e.pointerType === "mouse" && e.button !== 0) return
      disparo.current = false
      inicio.current = { x: e.clientX, y: e.clientY }
      cancelar()
      timer.current = window.setTimeout(() => {
        disparo.current = true
        navigator.vibrate?.(15)
        abrir()
      }, MANTENER_MS)
    },
    onPointerMove: (e: React.PointerEvent) => {
      const i = inicio.current
      if (i && Math.hypot(e.clientX - i.x, e.clientY - i.y) > 10) cancelar()
    },
    onPointerUp: cancelar,
    onPointerLeave: cancelar,
    onPointerCancel: cancelar,
    onContextMenu: (e: React.MouseEvent) => {
      if (!enLaFila(e)) return
      e.preventDefault()
      cancelar()
      disparo.current = true
      abrir()
    },
    onClickCapture: (e: React.MouseEvent) => {
      if (!enLaFila(e)) return
      if (disparo.current) {
        e.preventDefault()
        e.stopPropagation()
        disparo.current = false
      }
    },
  }
}
