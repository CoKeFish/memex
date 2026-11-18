// «Tirar para actualizar»: arrastrar hacia abajo desde arriba de la pantalla recarga lo que se ve,
// como en cualquier app del celular. Solo arranca con la página arriba del todo y sin una hoja
// abierta (Radix bloquea el body); el gesto horizontal o hacia arriba no cuenta.
import { useEffect, useRef, useState } from "react"

export const UMBRAL_PX = 70
const MAX_PX = 110

export function useTirarParaActualizar(actualizar: () => void): number {
  const [tiro, setTiro] = useState(0)
  const desde = useRef<{ x: number; y: number } | null>(null)
  const actual = useRef(0)

  useEffect(() => {
    const bloqueado = () =>
      document.body.style.pointerEvents === "none" || document.body.hasAttribute("data-scroll-locked")
    const start = (e: TouchEvent) => {
      // Arrastrar el mapa no es «tirar para actualizar».
      const enMapa = e.target instanceof Element && e.target.closest(".leaflet-container") != null
      if (window.scrollY > 0 || e.touches.length !== 1 || bloqueado() || enMapa) {
        desde.current = null
        return
      }
      desde.current = { x: e.touches[0].clientX, y: e.touches[0].clientY }
    }
    const move = (e: TouchEvent) => {
      const d = desde.current
      if (!d) return
      const dy = e.touches[0].clientY - d.y
      const dx = Math.abs(e.touches[0].clientX - d.x)
      if (dy <= 0 || dx > dy || window.scrollY > 0) {
        actual.current = 0
        setTiro(0)
        return
      }
      // Resistencia: cuesta más cuanto más se tira.
      actual.current = Math.min(MAX_PX, dy * 0.5)
      setTiro(actual.current)
    }
    const end = () => {
      if (actual.current >= UMBRAL_PX) actualizar()
      desde.current = null
      actual.current = 0
      setTiro(0)
    }
    window.addEventListener("touchstart", start, { passive: true })
    window.addEventListener("touchmove", move, { passive: true })
    window.addEventListener("touchend", end)
    window.addEventListener("touchcancel", end)
    return () => {
      window.removeEventListener("touchstart", start)
      window.removeEventListener("touchmove", move)
      window.removeEventListener("touchend", end)
      window.removeEventListener("touchcancel", end)
    }
  }, [actualizar])

  return tiro
}
