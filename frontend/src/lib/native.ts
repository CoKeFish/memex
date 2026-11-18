// ¿Corre dentro de la app del celular (WebView de Capacitor) o en un navegador? Un solo lugar para
// preguntarlo, así lo nativo (ubicación en segundo plano, pantalla «Celular») se enciende solo ahí.
import { Capacitor } from "@capacitor/core"

export function isNative(): boolean {
  return Capacitor.isNativePlatform()
}
