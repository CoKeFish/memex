import { useEffect, useRef, useState } from "react"
import { ChevronLeft, ChevronRight, Loader2, Lock } from "lucide-react"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Panel, PanelBody, PanelHeader } from "@/components/common/panel"
import { ErrorState } from "@/components/common/data-state"
import { monthLongLabel } from "@/lib/format"
import { spanDays } from "@/lib/span-days"
import { useAutoRefresh } from "@/state/auto-refresh"
import type { ConsolidatedEvent } from "@/types/domain"

const WEEKDAYS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]

function eventColor(e: ConsolidatedEvent): string {
  if (e.protected) return "var(--brand)"
  if (e.origins.includes("provider")) return "var(--origin-provider)"
  if (e.origins.includes("module")) return "var(--origin-module)"
  return "var(--origin-inbox)"
}

function dateKey(dt: Date): string {
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`
}

export function MonthGrid({
  events,
  onSelect,
  loading,
  error,
  focusDate,
  highlightIds,
}: {
  events: ConsolidatedEvent[]
  onSelect: (e: ConsolidatedEvent) => void
  loading?: boolean
  error?: string | null
  /** Salta el calendario al mes de esta fecha (YYYY-MM-DD) cuando cambia. */
  focusDate?: string | null
  /** Ids de eventos consolidados a resaltar (p.ej. los dos lados de un conflicto). */
  highlightIds?: number[]
}) {
  // «Hoy» sale del reloj vivo del shell (avanza cada 30 s con la pestaña visible), no de una
  // constante de carga: una pestaña abierta dos días marcaba como hoy el día en que se abrió.
  const { clock } = useAutoRefresh()
  const [cursor, setCursor] = useState(() => new Date(clock.getFullYear(), clock.getMonth(), 1))
  // Día con la lista completa desplegada (el «+N» de un día con más de 3 eventos).
  const [expandedDay, setExpandedDay] = useState<string | null>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const highlight = new Set(highlightIds ?? [])
  const hlKey = (highlightIds ?? []).join(",")

  // Saltar al mes de un conflicto enfocado: ajuste de estado al cambiar el prop (patrón React, sin
  // efecto). https://react.dev/learn/you-might-not-need-an-effect#adjusting-some-state-when-a-prop-changes
  const [lastFocus, setLastFocus] = useState(focusDate)
  if (focusDate && focusDate !== lastFocus) {
    setLastFocus(focusDate)
    const [y, m] = focusDate.split("-").map(Number)
    setCursor(new Date(y, m - 1, 1))
  }
  // Traer el calendario a la vista al resaltar un conflicto (side-effect del DOM → sí va en efecto).
  useEffect(() => {
    if (hlKey) panelRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
  }, [hlKey])
  const year = cursor.getFullYear()
  const month = cursor.getMonth()
  const first = new Date(year, month, 1)
  const startOffset = (first.getDay() + 6) % 7 // semana inicia lunes
  const gridStart = new Date(year, month, 1 - startOffset)
  const cells = Array.from({ length: 42 }, (_, i) => {
    const dt = new Date(gridStart)
    dt.setDate(gridStart.getDate() + i)
    return dt
  })

  // Un evento multi-día (curso del 7 al 11) ocupa TODOS sus días, no solo el de inicio: antes
  // «¿qué tengo el 9?» no lo mostraba aunque estuviera en curso. Tope de 62 días por evento
  // (un rango absurdo no inunda el grid).
  const byDay = new Map<string, ConsolidatedEvent[]>()
  for (const e of events) {
    for (const key of spanDays(e.startsOn, e.endsOn)) {
      const arr = byDay.get(key) ?? []
      arr.push(e)
      byDay.set(key, arr)
    }
  }
  const todayKey = dateKey(clock)

  return (
    <div ref={panelRef} className="scroll-mt-4">
    <Panel>
      <PanelHeader
        eyebrow="calendario · mes"
        title={<span className="capitalize">{monthLongLabel(cursor)}</span>}
        right={
          <div className="flex items-center gap-1">
            <Button variant="outline" size="icon" className="size-7" onClick={() => setCursor(new Date(year, month - 1, 1))} aria-label="Mes anterior">
              <ChevronLeft className="size-4" />
            </Button>
            <Button variant="outline" size="sm" className="h-7 text-xs" onClick={() => { const t = new Date(); setCursor(new Date(t.getFullYear(), t.getMonth(), 1)) }}>
              Hoy
            </Button>
            <Button variant="outline" size="icon" className="size-7" onClick={() => setCursor(new Date(year, month + 1, 1))} aria-label="Mes siguiente">
              <ChevronRight className="size-4" />
            </Button>
          </div>
        }
      />
      <PanelBody className="p-2">
        {error ? (
          <ErrorState detail={error} />
        ) : loading ? (
          <div className="flex items-center justify-center gap-2 py-24 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" /> Cargando eventos…
          </div>
        ) : (
          <div className="grid grid-cols-7 gap-1">
            {WEEKDAYS.map((w) => (
              <div key={w} className="eyebrow px-2 py-1 text-center">{w}</div>
            ))}
            {cells.map((dt, i) => {
              const key = dateKey(dt)
              const inMonth = dt.getMonth() === month
              const evs = byDay.get(key) ?? []
              return (
                <div
                  key={i}
                  className={cn(
                    "min-h-[4.75rem] rounded-md border border-border/60 p-1",
                    !inMonth && "opacity-40",
                    key === todayKey && "ring-1 ring-brand/60",
                    evs.some((e) => highlight.has(e.id)) && "ring-2 ring-status-review",
                  )}
                >
                  <div className={cn("num mb-0.5 px-1 text-[11px]", key === todayKey ? "font-bold text-brand" : "text-muted-foreground")}>
                    {dt.getDate()}
                  </div>
                  <div className="space-y-0.5">
                    {(expandedDay === key ? evs : evs.slice(0, 3)).map((e) => (
                      <button
                        type="button"
                        key={`${e.id}-${e.startsOn}`}
                        onClick={() => onSelect(e)}
                        className={cn(
                          "flex w-full items-center gap-1 truncate rounded px-1 py-0.5 text-left text-[10px] transition hover:brightness-125",
                          highlight.has(e.id) && "ring-1 ring-status-review",
                          // anuncio: borde discontinuo y fondo apagado — es una oportunidad en el
                          // mapa, no un compromiso de la persona
                          e.commitment === "anuncio" && "border border-dashed border-current/50 italic",
                        )}
                        style={{
                          background: `color-mix(in oklch, ${eventColor(e)} ${e.commitment === "anuncio" ? 6 : 16}%, transparent)`,
                          color: eventColor(e),
                        }}
                        title={`${e.startTime ? e.startTime + " " : ""}${e.title}${e.commitment === "anuncio" ? " · anuncio" : ""}${e.endsOn && e.endsOn > e.startsOn ? ` · ${e.startsOn} → ${e.endsOn}` : ""}`}
                      >
                        {e.protected && <Lock className="size-2.5 shrink-0" />}
                        <span className="truncate">
                          {e.startTime ? `${e.startTime} ` : ""}
                          {e.title}
                        </span>
                      </button>
                    ))}
                    {evs.length > 3 && (
                      <button
                        type="button"
                        onClick={() => setExpandedDay(expandedDay === key ? null : key)}
                        title={
                          expandedDay === key
                            ? "mostrar menos"
                            : evs.slice(3).map((e) => `${e.startTime ? e.startTime + " " : ""}${e.title}`).join("\n")
                        }
                        className="px-1 text-[10px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
                      >
                        {expandedDay === key ? "menos" : `+${evs.length - 3} más`}
                      </button>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </PanelBody>
    </Panel>
    </div>
  )
}
