// «Anotar»: alta rápida desde cualquier pantalla. Dos tipos, lo mínimo para cada uno: una tarea
// (qué y para cuándo) o un evento (qué, día y, si tiene, hora). Fechas con atajos (hoy, mañana)
// porque es lo que más se usa; el resto con el selector nativo del celular.
import { useState } from "react"
import { CalendarDays, Flag } from "lucide-react"
import { toast } from "sonner"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { cn } from "@/lib/utils"
import { crearEvento, crearTarea, type Repeticion } from "./datos"
import { hoyIso, nombreDia, sumarDias } from "./dias"

type Tipo = "tarea" | "evento"

const REPETICIONES: { key: Repeticion | ""; label: string }[] = [
  { key: "", label: "No se repite" },
  { key: "weekly", label: "Cada semana" },
  { key: "monthly", label: "Cada mes" },
  { key: "yearly", label: "Cada año" },
]

const campo =
  "h-12 w-full rounded-[6px] border-[2.5px] border-c-borde bg-c-sup px-3 text-[17px] font-medium outline-none focus-visible:shadow-[3px_3px_0_var(--c-azul)]"

function Chip({ activo, onClick, children }: { activo: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={activo}
      className={cn(
        "h-9 rounded-full border-2 border-c-borde px-3 text-[14px] font-bold transition-colors",
        activo ? "bg-c-amarillo text-c-sobre" : "bg-c-sup hover:bg-c-suave",
      )}
    >
      {children}
    </button>
  )
}

export function Anotar({
  abierto,
  onCerrar,
  onCreado,
}: {
  abierto: boolean
  onCerrar: () => void
  onCreado: () => void
}) {
  return (
    <Sheet open={abierto} onOpenChange={(o) => (o ? null : onCerrar())}>
      <SheetContent
        side="bottom"
        className="cliente mx-auto max-h-[92svh] max-w-lg overflow-y-auto rounded-t-[10px] border-[2.5px] border-c-borde bg-c-sup pb-[max(1rem,env(safe-area-inset-bottom))]"
      >
        <SheetHeader className="pb-0">
          <SheetTitle className="text-[24px] font-black tracking-tight">Anotar</SheetTitle>
          <SheetDescription className="sr-only">Una tarea o un evento nuevo</SheetDescription>
        </SheetHeader>
        <Formulario onCerrar={onCerrar} onCreado={onCreado} />
      </SheetContent>
    </Sheet>
  )
}

/** Se monta cada vez que se abre la hoja: arranca vacío sin tener que limpiar estado. */
function Formulario({ onCerrar, onCreado }: { onCerrar: () => void; onCreado: () => void }) {
  const hoy = hoyIso()
  const [tipo, setTipo] = useState<Tipo>("tarea")
  const [titulo, setTitulo] = useState("")
  const [fecha, setFecha] = useState<string | null>(null)
  const [hora, setHora] = useState("")
  const [lugar, setLugar] = useState("")
  const [importante, setImportante] = useState(false)
  const [repite, setRepite] = useState<Repeticion | "">("")
  const [enviando, setEnviando] = useState(false)

  const fechaEvento = fecha ?? hoy
  const fechaElegida = tipo === "evento" ? fechaEvento : fecha
  const listo = titulo.trim().length > 0 && !enviando

  async function guardar() {
    if (!listo) return
    setEnviando(true)
    try {
      if (tipo === "tarea") {
        const r = await crearTarea({
          title: titulo.trim(),
          dueOn: fecha,
          priority: importante ? "alta" : "normal",
        })
        toast.success(r.yaExistia ? "Ya estaba anotada" : "Tarea anotada", {
          description: r.tarea.title,
        })
      } else {
        const r = await crearEvento({
          title: titulo.trim(),
          startsOn: fechaEvento,
          startTime: hora || null,
          endTime: null,
          location: lugar.trim(),
          every: repite || null,
        })
        toast.success("Evento agendado", {
          description: `${nombreDia(fechaEvento, hoy)}${hora ? ` a las ${hora}` : ""}${r.repeticion ? ` · ${r.repeticion}` : ""}`,
        })
        if (r.posibleDuplicado) toast.info("Se parece a un evento que ya estaba; queda para revisar.")
      }
      onCreado()
      onCerrar()
    } catch (e) {
      toast.error(`No se pudo guardar: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setEnviando(false)
    }
  }

  const atajos: { label: string; value: string | null }[] =
    tipo === "tarea"
      ? [
          { label: "Sin fecha", value: null },
          { label: "Hoy", value: hoy },
          { label: "Mañana", value: sumarDias(hoy, 1) },
          { label: "En una semana", value: sumarDias(hoy, 7) },
        ]
      : [
          { label: "Hoy", value: hoy },
          { label: "Mañana", value: sumarDias(hoy, 1) },
        ]

  return (
    <form
      className="space-y-4 px-4"
      onSubmit={(ev) => {
        ev.preventDefault()
        void guardar()
      }}
    >
      <div className="c-caja grid grid-cols-2 gap-1 bg-c-sup p-1 text-[15px]">
        {(["tarea", "evento"] as Tipo[]).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => {
              setTipo(t)
              setFecha(null)
            }}
            className={cn(
              "h-10 rounded-[4px] border-2 font-extrabold transition-colors",
              tipo === t ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent text-c-tenue",
            )}
          >
            {t === "tarea" ? "Tarea" : "Evento"}
          </button>
        ))}
      </div>

      <input
        autoFocus
        className={campo}
        placeholder={tipo === "tarea" ? "¿Qué hay que hacer?" : "¿Qué pasa?"}
        value={titulo}
        onChange={(e) => setTitulo(e.target.value)}
        maxLength={300}
        enterKeyHint="done"
      />

      <div className="space-y-2">
        <p className="text-[14px] text-c-tenue">{tipo === "tarea" ? "Para cuándo" : "Cuándo"}</p>
        <div className="flex flex-wrap gap-2">
          {atajos.map((a) => (
            <Chip key={a.label} activo={fechaElegida === a.value} onClick={() => setFecha(a.value)}>
              {a.label}
            </Chip>
          ))}
          <label className="relative inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-full border-2 border-c-borde bg-c-sup px-3 text-[14px] font-bold">
            <CalendarDays className="size-4" aria-hidden />
            {fechaElegida && !atajos.some((x) => x.value === fechaElegida)
              ? nombreDia(fechaElegida, hoy)
              : "Otra fecha"}
            {/* El selector nativo queda debajo, invisible: la etiqueta dice la fecha en español. */}
            <input
              type="date"
              aria-label="Otra fecha"
              className="absolute inset-0 cursor-pointer opacity-0"
              value={fechaElegida ?? ""}
              onChange={(e) => setFecha(e.target.value || null)}
              onClick={(e) => {
                try {
                  e.currentTarget.showPicker()
                } catch {
                  // sin showPicker: el clic nativo abre el selector
                }
              }}
            />
          </label>
        </div>
      </div>

      {tipo === "tarea" ? (
        <button
          type="button"
          role="checkbox"
          aria-checked={importante}
          onClick={() => setImportante((v) => !v)}
          className="flex h-11 items-center gap-3 text-[15px] font-bold"
        >
          <span
            className={cn(
              "c-boton flex size-7 items-center justify-center",
              importante ? "bg-c-borde text-c-sup" : "bg-c-sup",
            )}
          >
            {importante ? <Flag className="size-4" strokeWidth={3} aria-hidden /> : null}
          </span>
          Es importante
        </button>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1 text-[14px] text-c-tenue">
              Hora (opcional)
              <input type="time" className={campo} value={hora} onChange={(e) => setHora(e.target.value)} />
            </label>
            <label className="space-y-1 text-[14px] text-c-tenue">
              Se repite
              <select className={campo} value={repite} onChange={(e) => setRepite(e.target.value as Repeticion | "")}>
                {REPETICIONES.map((r) => (
                  <option key={r.key} value={r.key}>
                    {r.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <input
            className={campo}
            placeholder="Dónde (opcional)"
            value={lugar}
            onChange={(e) => setLugar(e.target.value)}
            maxLength={300}
          />
        </>
      )}

      <button
        type="submit"
        disabled={!listo}
        className="c-boton w-full bg-c-amarillo py-3 text-[17px] font-black text-c-sobre disabled:opacity-40"
      >
        {enviando ? "Guardando…" : "Guardar"}
      </button>
    </form>
  )
}
