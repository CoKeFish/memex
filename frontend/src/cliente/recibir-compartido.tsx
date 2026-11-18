// Recibe lo que otra app comparte con memex (menú Compartir de Android) y lo guarda sin preguntar
// nada: avisa «Guardado» y muestra la lista. También envía lo que quedó en la cola del dispositivo
// cuando no había conexión con el PC. Sin interfaz: vive en el marco de la app.
import { useCallback, useEffect, useRef } from "react"
import { useNavigate } from "react-router-dom"
import { toast } from "sonner"
import { sinConexionReciente, useConexion } from "@/lib/conexion"
import { alCompartir, tomarCompartido } from "@/mobile/compartido"
import { enviarCola, guardar } from "./guardados"

export function RecibirCompartido({ version, onCambio }: { version: number; onCambio: () => void }) {
  const navigate = useNavigate()
  const ocupado = useRef(false)

  const recibir = useCallback(async () => {
    // Un solo recibo a la vez: el aviso del sistema y el arranque pueden coincidir.
    if (ocupado.current) return
    ocupado.current = true
    try {
      for (let c = await tomarCompartido(); c; c = await tomarCompartido()) {
        // El servidor puede tardar en contestar (o no contestar): que se vea que algo pasa.
        const aviso = toast.loading("Guardando…")
        try {
          const r = await guardar({ texto: c.texto, titulo: c.titulo, origen: "compartir" })
          if (r === "en_cola") toast.info("Sin conexión con tu PC: se guardará al volver", { id: aviso })
          else toast.success(r === "repetido" ? "Ya lo tenías guardado" : "Guardado", { id: aviso })
          onCambio()
          navigate("/app/guardados")
        } catch (e) {
          toast.error(`No se pudo guardar: ${e instanceof Error ? e.message : String(e)}`, { id: aviso })
        }
      }
    } finally {
      ocupado.current = false
    }
  }, [navigate, onCambio])

  useEffect(() => {
    void recibir()
    return alCompartir(() => void recibir())
  }, [recibir])

  // Lo que esperaba sin conexión se envía al abrir la app, cuando el PC vuelve a contestar y cada
  // vez que la app se actualiza (`version`: al volver a ella, al tirar hacia abajo, tras guardar
  // algo). Con el aviso de «sin conexión» puesto no se insiste: las lecturas prueban el servidor y,
  // cuando contesta, el aviso se va y esto corre.
  const { sinConexion } = useConexion()
  useEffect(() => {
    if (sinConexion || sinConexionReciente()) return
    void enviarCola().then((n) => {
      if (n > 0) {
        toast.success(n === 1 ? "Se guardó lo que estaba esperando" : `Se guardaron ${n} que estaban esperando`)
        onCambio()
      }
    })
  }, [sinConexion, version, onCambio])

  return null
}
