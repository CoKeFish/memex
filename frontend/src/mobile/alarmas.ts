// Avisos con ventana propia en la app del celular: a la hora suena una vez y, con el celular bloqueado
// o la pantalla apagada, se abre SOLA una ventana de memex (como la del reloj, pero nuestra) con la
// lista de lo que hay que hacer, atajos (pedir el Uber, ver la ruta), Listo y Posponer 10 min. Lo nativo (plugin `Alarmas`, en
// android/…/alarmas) programa, suena y sobrevive a reinicios; acá se dice QUÉ alarmas hay, por
// grupo: programar un grupo reemplaza solo las de ese grupo (preparativos, más adelante otros).
import { registerPlugin } from "@capacitor/core"
import { LocalNotifications } from "@capacitor/local-notifications"
import { isNative } from "@/lib/native"

export interface Alarma {
  id: string
  /** Cuándo suena (epoch ms). */
  at: number
  titulo: string
  cuerpo?: string
  /** La lista que se muestra en la ventana (los preparativos). */
  items?: string[]
  /** Botones rápidos: un enlace externo (pedir el Uber, ver la ruta) o una ruta de la app. */
  acciones?: { texto: string; url: string }[]
  /** Ruta de la app que abre «Abrir en memex». */
  link?: string
}

export interface EstadoAlarmas {
  notificaciones: boolean
  exactas: boolean
  /** Abrir la ventana sola con el celular bloqueado (Android lo deja apagar por app). */
  pantallaCompleta: boolean
  /** «Aparecer encima de otras apps»: abrir la ventana también con el celular en uso. */
  encima: boolean
  programadas: number
}

export interface NovedadesAlarmas {
  /** Las alarmas que se marcaron «Listo» desde la ventana o la notificación. */
  hechas: string[]
  /** «Abrir en memex»: la ruta a la que ir. */
  abrir: string | null
}

interface AlarmasPlugin {
  programar(o: { grupo: string; alarmas: Alarma[]; oscuro?: boolean }): Promise<{ programadas: number }>
  novedades(): Promise<NovedadesAlarmas>
  estado(): Promise<EstadoAlarmas>
  abrirAjuste(o: { cual: "pantallaCompleta" | "exactas" | "notificaciones" | "encima" }): Promise<void>
  probar(o: { segundos: number }): Promise<void>
}

const Nativo = registerPlugin<AlarmasPlugin>("Alarmas")

export async function programarAlarmas(grupo: string, alarmas: Alarma[]): Promise<number> {
  if (!isNative()) return 0
  // la ventana del aviso sigue el tema que la persona eligió en la app
  const oscuro = document.documentElement.classList.contains("dark")
  const r = await Nativo.programar({ grupo, alarmas, oscuro })
  return r.programadas
}

export async function novedadesAlarmas(): Promise<NovedadesAlarmas> {
  if (!isNative()) return { hechas: [], abrir: null }
  return Nativo.novedades()
}

export async function estadoAlarmas(): Promise<EstadoAlarmas | null> {
  if (!isNative()) return null
  return Nativo.estado()
}

export async function pedirPermisoAlarmas(
  cual: "pantallaCompleta" | "exactas" | "notificaciones" | "encima",
): Promise<void> {
  if (cual === "notificaciones") {
    const r = await LocalNotifications.requestPermissions()
    if (r.display === "granted") return
  }
  await Nativo.abrirAjuste({ cual })
}

export async function probarAlarma(segundos = 10): Promise<void> {
  if (isNative()) await Nativo.probar({ segundos })
}
