// «Avisos»: lo que memex avisó (resumen del día, plazos, pagos), nuevos primero. Tocar un aviso lo
// marca leído y lleva a donde corresponde; la X lo quita. Los avisos del sistema (una fuente que
// dejó de llegar, una cuenta caída, un proceso trabado) van aparte, abajo: no se mezclan con lo
// tuyo, pero tampoco se esconden en la consola (Outlook estuvo 5 días caído sin que se viera).
// Arriba de todo, los grupos nuevos de Telegram/WhatsApp que memex todavía no lee, para elegir si
// registrarlos (el mismo aviso llega por Telegram con botones).
import { useMemo, useState } from "react"
import { useNavigate } from "react-router-dom"
import { X } from "lucide-react"
import { toast } from "sonner"
import { decidirChat, fetchChatsNuevos, type ChatDecision, type ChatNuevo } from "@/data/chats-nuevos"
import {
  dismissNotification,
  fetchNotifications,
  markNotificationRead,
  readAllNotifications,
} from "@/data/notifications"
import { useAsync } from "@/lib/use-async"
import { cn } from "@/lib/utils"
import type { PersistedNotification } from "@/types/domain"
import { enlaceEnApp, hoyIso, nombreDia, zonaActual } from "../dias"
import { useRecarga } from "../recarga"
import { Cargando, ErrorCarga, Lista, Seccion, Vacio } from "../ui"

function hora(iso: string): string {
  return new Intl.DateTimeFormat("es-CO", {
    timeZone: zonaActual(),
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso))
}

export function AvisosPage() {
  const hoy = hoyIso()
  const navigate = useNavigate()
  const { version, recargar } = useRecarga()
  const feed = useAsync(fetchNotifications, [version])
  const [quitados, setQuitados] = useState<Set<number>>(new Set())
  const [leidos, setLeidos] = useState<Set<number>>(new Set())
  const grupos = useAsync(fetchChatsNuevos, [version])
  const [decididos, setDecididos] = useState<Set<number>>(new Set())
  const gruposNuevos = (grupos.data ?? []).filter((g) => !decididos.has(g.id))

  async function decidir(g: ChatNuevo, decision: ChatDecision) {
    setDecididos((s) => new Set(s).add(g.id))
    try {
      toast.success(await decidirChat(g.id, decision))
      recargar()
    } catch (e) {
      setDecididos((s) => {
        const next = new Set(s)
        next.delete(g.id)
        return next
      })
      toast.error(`No se pudo guardar: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  const personales = useMemo(
    () =>
      (feed.data?.items ?? []).filter(
        // El aviso de grupo nuevo se contesta en su propia sección (con los botones).
        (n) => n.audience === "personal" && n.kind !== "chats.nuevo" && !quitados.has(n.id),
      ),
    [feed.data, quitados],
  )
  const sistema = useMemo(
    () =>
      (feed.data?.items ?? [])
        .filter((n) => n.audience === "sistema" && !quitados.has(n.id))
        .sort((a, b) => Number(!!a.readAt) - Number(!!b.readAt)),
    [feed.data, quitados],
  )
  const esNuevo = (n: PersistedNotification) => !n.readAt && !leidos.has(n.id)
  const nuevos = personales.filter(esNuevo)
  const anteriores = personales.filter((n) => !esNuevo(n))

  function abrir(n: PersistedNotification) {
    setLeidos((s) => new Set(s).add(n.id))
    void markNotificationRead(n.id).then(recargar)
    const to = enlaceEnApp(n.deepLink)
    if (to) navigate(to)
    else if (n.audience === "sistema" && n.deepLink?.startsWith("/")) navigate(n.deepLink)
  }

  async function quitar(n: PersistedNotification) {
    setQuitados((s) => new Set(s).add(n.id))
    try {
      await dismissNotification(n.id)
      recargar()
    } catch (e) {
      setQuitados((s) => {
        const next = new Set(s)
        next.delete(n.id)
        return next
      })
      toast.error(`No se pudo quitar: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  async function leerTodo() {
    setLeidos(new Set(personales.map((n) => n.id)))
    await readAllNotifications()
    recargar()
  }

  const fila = (n: PersistedNotification) => (
    <div key={n.id} className="flex items-start">
      <button
        type="button"
        onClick={() => abrir(n)}
        className="flex min-w-0 flex-1 gap-3 px-4 py-3.5 text-left hover:bg-c-suave"
      >
        <span
          className={cn(
            "mt-1.5 size-3 shrink-0 rounded-full border-2 border-c-borde",
            esNuevo(n) ? "bg-c-lila" : "bg-transparent",
          )}
          aria-label={esNuevo(n) ? "Nuevo" : undefined}
        />
        <span className="min-w-0 flex-1 space-y-1">
          <span className={cn("block text-[16px] leading-snug", esNuevo(n) ? "font-extrabold" : "font-semibold")}>
            {n.audience === "sistema" && n.severity === "critica" ? (
              <span className="mr-1.5 inline-block rounded-[4px] border-2 border-c-borde bg-c-coral px-1 text-[12px] font-extrabold text-c-sobre align-middle">
                Urgente
              </span>
            ) : null}
            {n.title}
          </span>
          {n.body ? <span className="line-clamp-3 text-[15px] font-medium text-c-tenue">{n.body}</span> : null}
          <span className="block text-[13px] font-bold text-c-tenue">
            {nombreDia(hoyIso(new Date(n.createdAt)), hoy)}, {hora(n.createdAt)}
          </span>
        </span>
      </button>
      <button
        type="button"
        aria-label={`Quitar el aviso: ${n.title}`}
        onClick={() => void quitar(n)}
        className="c-boton m-2.5 inline-flex size-10 shrink-0 items-center justify-center bg-c-sup"
      >
        <X className="size-4" />
      </button>
    </div>
  )

  return (
    <div className="mx-auto max-w-2xl space-y-7">
      <header className="flex items-end justify-between gap-3">
        <h1 className="text-[32px] leading-none font-black tracking-tight">Avisos</h1>
        {nuevos.length > 0 ? (
          <button
            type="button"
            onClick={() => void leerTodo()}
            className="c-boton bg-c-sup px-3 py-1.5 text-[14px] font-bold"
          >
            Marcar todo como leído
          </button>
        ) : null}
      </header>

      {gruposNuevos.length > 0 ? (
        <Seccion titulo="Grupos nuevos" cuenta={gruposNuevos.length}>
          <p className="text-[14px] font-medium text-c-tenue">
            Entraste a estos grupos. Cercano: memex lo lee todo. Abierto: solo te avisa si te hablan o te piden algo.
          </p>
          <Lista>
            {gruposNuevos.map((g) => (
              <div key={g.id} className="space-y-2.5 px-4 py-3.5">
                <span className="block text-[16px] leading-snug font-extrabold">
                  {g.nombre || "Grupo sin nombre"}
                  <span className="ml-2 text-[13px] font-bold text-c-tenue">
                    {g.plataforma === "telegram" ? "Telegram" : "WhatsApp"}
                  </span>
                </span>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void decidir(g, "cercano")}
                    className="c-boton bg-c-lila px-3 py-1.5 text-[14px] font-bold"
                  >
                    Cercano
                  </button>
                  <button
                    type="button"
                    onClick={() => void decidir(g, "abierto")}
                    className="c-boton bg-c-sup px-3 py-1.5 text-[14px] font-bold"
                  >
                    Abierto
                  </button>
                  <button
                    type="button"
                    onClick={() => void decidir(g, "no")}
                    className="c-boton bg-c-sup px-3 py-1.5 text-[14px] font-bold"
                  >
                    No registrar
                  </button>
                </div>
              </div>
            ))}
          </Lista>
        </Seccion>
      ) : null}

      {feed.error ? (
        <ErrorCarga mensaje={feed.error} reintentar={feed.reload} />
      ) : !feed.data ? (
        <Cargando filas={4} />
      ) : personales.length === 0 ? (
        <Vacio>No hay avisos. Cuando haya un plazo, un pago o el resumen del día, aparece acá.</Vacio>
      ) : (
        <>
          {nuevos.length > 0 ? (
            <Seccion titulo="Nuevos" cuenta={nuevos.length}>
              <Lista>{nuevos.map(fila)}</Lista>
            </Seccion>
          ) : null}
          {anteriores.length > 0 ? (
            <Seccion titulo="Leídos">
              <Lista>{anteriores.map(fila)}</Lista>
            </Seccion>
          ) : null}
        </>
      )}

      {sistema.length > 0 ? (
        <Seccion titulo="Del sistema" cuenta={sistema.filter(esNuevo).length}>
          <p className="text-[14px] font-medium text-c-tenue">
            Lo que le pasa a memex por dentro: una fuente que dejó de llegar, una cuenta que hay que reconectar.
          </p>
          <Lista>{sistema.map(fila)}</Lista>
        </Seccion>
      ) : null}
    </div>
  )
}
