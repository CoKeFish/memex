// «Ver mensaje»: de dónde salió una tarea, un evento o un pago. Si salió de un solo correo de Gmail,
// el toque abre ese correo exacto en Gmail; si son varios mensajes o vienen de otra fuente
// (Outlook de escritorio, Telegram, WhatsApp), una hoja los lista con su enlace: Gmail afuera, el
// resto en la vista del mensaje dentro de memex.
import { useState } from "react"
import { Link } from "react-router-dom"
import { ExternalLink, Mail } from "lucide-react"
import { toast } from "sonner"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { fetchOrigen, type Origen } from "./datos"
import { hoyIso, nombreDia, zonaActual } from "./dias"

function abrirAfuera(url: string) {
  // En la app del celular un enlace a otro dominio sale al navegador (o a la app de Gmail).
  window.open(url, "_blank", "noopener")
}

function hora(iso: string): string {
  return new Intl.DateTimeFormat("es-CO", { timeZone: zonaActual(), hour: "2-digit", minute: "2-digit" }).format(
    new Date(iso),
  )
}

export function VerOrigen({ ids }: { ids: number[] }) {
  const [lista, setLista] = useState<Origen[] | null>(null)
  const [cargando, setCargando] = useState(false)
  if (ids.length === 0) return null

  async function ver() {
    setCargando(true)
    try {
      const o = await fetchOrigen(ids)
      if (o.length === 1 && o[0].urlExterna) abrirAfuera(o[0].urlExterna)
      else if (o.length === 0) toast.info("No se encontró el mensaje de origen.")
      else setLista(o)
    } catch (e) {
      toast.error(`No se pudo abrir: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setCargando(false)
    }
  }

  const hoy = hoyIso()
  return (
    <>
      <button
        type="button"
        onClick={() => void ver()}
        disabled={cargando}
        className="inline-flex h-7 items-center gap-1 rounded-full border-2 border-c-borde bg-c-sup px-2.5 text-[13px] font-bold text-c-tinta disabled:opacity-50"
      >
        <Mail className="size-3.5" aria-hidden />
        {cargando ? "Abriendo…" : ids.length > 1 ? `Ver mensajes (${ids.length})` : "Ver mensaje"}
      </button>
      <Sheet open={lista != null} onOpenChange={(o) => (o ? null : setLista(null))}>
        <SheetContent
          side="bottom"
          className="cliente mx-auto max-h-[85svh] max-w-lg overflow-y-auto rounded-t-[10px] border-[2.5px] border-c-borde bg-c-sup pb-[max(1rem,env(safe-area-inset-bottom))]"
        >
          <SheetHeader className="pb-0">
            <SheetTitle className="pr-8 text-[22px] font-black tracking-tight">De dónde salió</SheetTitle>
            <SheetDescription className="sr-only">Los mensajes de los que salió este elemento</SheetDescription>
          </SheetHeader>
          <div className="space-y-3 px-4">
            {(lista ?? []).map((m) => (
              <div key={m.id} className="c-caja space-y-2 bg-c-sup px-4 py-3">
                <div className="flex items-center gap-2 text-[13px] font-bold text-c-tenue">
                  <span className="rounded-full border-2 border-c-borde bg-c-amarillo px-2 text-c-sobre">
                    {m.fuente}
                  </span>
                  <span>
                    {nombreDia(hoyIso(new Date(m.fecha)), hoy)}, {hora(m.fecha)}
                  </span>
                </div>
                {m.asunto ? <p className="text-[16px] leading-snug font-bold">{m.asunto}</p> : null}
                {m.remitente ? <p className="text-[14px] font-medium text-c-tenue">De {m.remitente}</p> : null}
                <div className="flex gap-2 pt-1">
                  {m.urlExterna ? (
                    <button
                      type="button"
                      onClick={() => abrirAfuera(m.urlExterna!)}
                      className="c-boton inline-flex h-10 flex-1 items-center justify-center gap-1.5 bg-c-azul text-[14px] font-extrabold text-c-sobre"
                    >
                      <ExternalLink className="size-4" aria-hidden />
                      Abrir en {m.fuente}
                    </button>
                  ) : null}
                  <Link
                    to={`/datos/${m.id}`}
                    className="c-boton inline-flex h-10 flex-1 items-center justify-center bg-c-sup text-[14px] font-bold"
                  >
                    Ver en memex
                  </Link>
                </div>
              </div>
            ))}
          </div>
        </SheetContent>
      </Sheet>
    </>
  )
}
