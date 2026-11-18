// Los avisos con ventana propia desde el cliente: mantiene programados los de los preparativos (cada
// vez que la lista cambia), aplica lo que se hizo desde la ventana («Listo» marca los preparativos,
// «Abrir en memex» navega) y muestra si el celular deja abrir la ventana sola.
import { useEffect, useRef, useState } from "react"
import { AlarmClock, BellRing } from "lucide-react"
import { useNavigate } from "react-router-dom"
import { marcarPreparativo } from "@/data/preparativos"
import { avisosDePreparativos, GRUPO_PREPARATIVOS, preparativosDeAviso } from "@/lib/alarmas-preparativos"
import { isNative } from "@/lib/native"
import {
  estadoAlarmas,
  novedadesAlarmas,
  pedirPermisoAlarmas,
  probarAlarma,
  programarAlarmas,
  type EstadoAlarmas,
} from "@/mobile/alarmas"
import { usePreparativos } from "./usePreparativos"

/** Sin interfaz: vive en el shell de la app. En el navegador no hace nada. */
export function AlarmasEnSegundoPlano() {
  if (!isNative()) return null
  return <Sincronizar />
}

function Sincronizar() {
  const { items } = usePreparativos()
  const navigate = useNavigate()
  // Lo marcado «Listo» antes de que lleguen los preparativos se aplica cuando lleguen.
  const hechasPendientes = useRef<string[]>([])

  useEffect(() => {
    if (!items) return
    void programarAlarmas(GRUPO_PREPARATIVOS, avisosDePreparativos(items, Date.now())).catch(() => undefined)
  }, [items])

  useEffect(() => {
    const aplicar = () => {
      if (!items) return
      for (const id of hechasPendientes.current.splice(0)) {
        for (const p of preparativosDeAviso(id, items)) marcarPreparativo(p.id, "listo")
      }
    }
    const revisar = () => {
      if (document.hidden) return
      void novedadesAlarmas()
        .then(({ hechas, abrir }) => {
          hechasPendientes.current.push(...hechas)
          aplicar()
          if (abrir) navigate(abrir)
        })
        .catch(() => undefined)
    }
    aplicar()
    revisar()
    document.addEventListener("visibilitychange", revisar)
    return () => document.removeEventListener("visibilitychange", revisar)
  }, [items, navigate])

  return null
}

/** En «Preparativos»: si el celular deja abrir la ventana sola, qué falta y un aviso de prueba. */
export function PanelAlarmas() {
  const [estado, setEstado] = useState<EstadoAlarmas | null>(null)
  const [probando, setProbando] = useState(false)

  useEffect(() => {
    if (!isNative()) return
    const leer = () => {
      if (!document.hidden) void estadoAlarmas().then(setEstado, () => undefined)
    }
    leer()
    // al volver de los ajustes del sistema, el permiso pudo cambiar
    document.addEventListener("visibilitychange", leer)
    return () => document.removeEventListener("visibilitychange", leer)
  }, [])

  if (!isNative() || !estado) return null
  const falta: { cual: "notificaciones" | "pantallaCompleta" | "exactas" | "encima"; texto: string }[] = []
  if (!estado.notificaciones) falta.push({ cual: "notificaciones", texto: "Permitir notificaciones" })
  if (!estado.pantallaCompleta)
    falta.push({ cual: "pantallaCompleta", texto: "Permitir que se abra sola con el celular bloqueado" })
  if (!estado.exactas) falta.push({ cual: "exactas", texto: "Permitir avisos a la hora exacta" })
  if (!estado.encima) falta.push({ cual: "encima", texto: "Permitir que aparezca encima mientras usas el celular" })

  return (
    <div className="c-caja space-y-3 bg-c-sup px-4 py-3.5">
      <div className="flex items-start gap-3">
        <AlarmClock className="mt-0.5 size-5 shrink-0" aria-hidden />
        <p className="text-[15px] leading-snug font-semibold">
          {falta.length === 0
            ? "A la hora de cada preparativo se abre sola una ventana con la lista, pedir el Uber y Listo."
            : "Para que la ventana de los preparativos se abra sola, falta un permiso:"}
        </p>
      </div>
      {falta.map((f) => (
        <button
          key={f.cual}
          type="button"
          onClick={() => void pedirPermisoAlarmas(f.cual)}
          className="c-boton h-11 w-full bg-c-amarillo text-[15px] font-extrabold text-c-sobre"
        >
          {f.texto}
        </button>
      ))}
      <button
        type="button"
        disabled={probando}
        onClick={() => {
          setProbando(true)
          void probarAlarma(10).finally(() => window.setTimeout(() => setProbando(false), 10_000))
        }}
        className="c-boton inline-flex h-11 w-full items-center justify-center gap-2 bg-c-sup text-[15px] font-extrabold"
      >
        <BellRing className="size-4" aria-hidden />
        {probando ? "Se abre en 10 segundos: bloquea el celular" : "Probar la ventana de aviso"}
      </button>
    </div>
  )
}
