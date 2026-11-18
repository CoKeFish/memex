// /mapa — dónde dice el calendario que estuviste o vas a estar: un punto por lugar, una línea por
// día (el recorrido), pasado en línea continua y futuro en punteado. NO es GPS: cuando exista la
// app, la traza real se superpone a esto. Las anclas (casa, universidad) se marcan aparte.

import { useEffect, useMemo, useState } from "react"
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet"
import "leaflet/dist/leaflet.css"
import { Loader2, MapPinned, RefreshCw } from "lucide-react"
import { toast } from "sonner"
import { PageHeader } from "@/components/common/page-header"
import { Panel, PanelBody, PanelHeader } from "@/components/common/panel"
import { EmptyState, ErrorState } from "@/components/common/data-state"
import { fetchGeoMap, type GeoMap, type GeoMapDay } from "@/data/geo"
import { fetchTransportPlanHorizon, recomputeTransportPlan, type TransportHorizon } from "@/data/transport"
import { legLine, legPaths, legTone, legsByEvent, type LegTone } from "@/lib/transport"
import {
  FILTERS,
  PRESETS,
  boundsOf,
  dayColor,
  dayLabel,
  daySegments,
  filterDays,
  isPastDay,
  presetRange,
  segmentPath,
  shapeKey,
  stopLabel,
  visitRadius,
  type LatLng,
  type MapFilter,
  type MapPreset,
} from "@/lib/mapa"
import { useAsync } from "@/lib/use-async"
import { cn } from "@/lib/utils"

// Teselas de OpenStreetMap: sin llave (CARTO exige API key desde 2026). El tema oscuro se logra
// invirtiendo las teselas por CSS (`.dark .leaflet-tile-pane` en index.css), no con otro proveedor.
const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
const ANCHOR_COLOR = "#d64545"
const PLACE_COLOR = "#2f7fb8"
const COARSE_COLOR = "#8a8f98"
/** Rutas reales del plan del día (Maps): carro continuo, bus punteado. */
const ROUTE_COLORS: Record<string, string> = { uber: "#e0862a", transit: "#2e9a5c" }
const LEG_TONE_CLASS: Record<LegTone, string> = {
  ok: "text-status-ok",
  review: "text-status-review",
  error: "text-status-error",
  muted: "text-muted-foreground",
}

function todayIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

/** Encuadra el mapa a los puntos cuando cambian (un día elegido o todo el rango). */
function FitBounds({ points }: { points: LatLng[] }) {
  const map = useMap()
  useEffect(() => {
    const b = boundsOf(points)
    if (!b) return
    if (b[0][0] === b[1][0] && b[0][1] === b[1][1]) map.setView(b[0], 15)
    else map.fitBounds(b, { padding: [32, 32], maxZoom: 16 })
  }, [map, points])
  return null
}

function Chip({ active, onClick, children, title }: { active: boolean; onClick: () => void; children: React.ReactNode; title?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      className={cn(
        "rounded-md border px-2.5 py-1 text-xs transition-colors",
        active ? "border-foreground/40 bg-foreground/10 text-foreground" : "border-border text-muted-foreground hover:text-foreground",
      )}
    >
      {children}
    </button>
  )
}

export function MapaPage() {
  const today = todayIso()
  const [preset, setPreset] = useState<MapPreset>("futuro")
  const [filter, setFilter] = useState<MapFilter>("mios")
  const [includeCoarse, setIncludeCoarse] = useState(false)
  const [pickedDay, setSelectedDay] = useState<string | null>(null)
  const range = presetRange(preset, today)
  const { data, loading, error } = useAsync<GeoMap>(() => fetchGeoMap(range.from, range.to), [range.from, range.to])
  // El plan del día (hoy + horizonte): tramos con hora de salida y el trazado real de cada ruta.
  // Solo lectura de la tabla; «Recalcular rutas» es la única acción que llama a Maps.
  const { data: plan, reload: reloadPlan } = useAsync<TransportHorizon>(() => fetchTransportPlanHorizon(today), [today])
  const legs = useMemo(() => legsByEvent(plan?.legs ?? []), [plan])
  const [recomputing, setRecomputing] = useState(false)

  const days: GeoMapDay[] = useMemo(() => filterDays(data?.days ?? [], filter), [data, filter])
  // El día elegido solo vale mientras siga en el rango/filtro actual (derivado, sin efecto).
  const selectedDay = pickedDay && days.some((d) => d.date === pickedDay) ? pickedDay : null
  const routeLegs = useMemo(
    () =>
      (plan?.legs ?? []).filter((l) =>
        selectedDay ? l.date === selectedDay : days.some((d) => d.date === l.date),
      ),
    [plan, selectedDay, days],
  )

  async function recompute() {
    setRecomputing(true)
    try {
      const r = await recomputeTransportPlan(today, plan?.horizonDays ?? 2)
      const tramos = r.days.reduce((n, d) => n + d.legs, 0)
      toast.success(`Rutas recalculadas: ${tramos} tramos · ${r.calls} ${r.calls === 1 ? "llamada" : "llamadas"} a Maps`)
      reloadPlan()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "No se pudo recalcular")
    } finally {
      setRecomputing(false)
    }
  }
  const visiblePlaceIds = useMemo(() => new Set(days.flatMap((d) => d.stops.map((s) => s.placeId))), [days])
  const places = useMemo(
    () => (data?.places ?? []).filter((p) => p.source === "ancla" || visiblePlaceIds.has(p.id)),
    [data, visiblePlaceIds],
  )
  const focusPoints: LatLng[] = useMemo(() => {
    const pool = selectedDay ? days.filter((d) => d.date === selectedDay) : days
    const pts = pool.flatMap((d) => d.stops.filter((s) => includeCoarse || !s.coarse).map((s): LatLng => [s.lat, s.lng]))
    if (pts.length > 0) return pts
    // sin paradas visibles: encuadrar a las anclas o a todo lo que haya
    return places.filter((p) => includeCoarse || !p.coarse).map((p): LatLng => [p.lat, p.lng])
  }, [days, places, selectedDay, includeCoarse])

  const stopsTotal = days.reduce((n, d) => n + d.stops.length, 0)
  const coarseTotal = days.reduce((n, d) => n + d.stops.filter((s) => s.coarse).length, 0)

  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="geo · desplazamientos"
        title="Mapa"
        description="Dónde dice tu calendario que estuviste o vas a estar: un punto por lugar y una línea por día (el recorrido). Pasado en línea continua, futuro en punteado. Todavía no es GPS: cuando exista la app, la traza real se superpone."
      />
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="eyebrow mr-1">rango</span>
        {PRESETS.map((p) => (
          <Chip key={p.id} active={preset === p.id} onClick={() => setPreset(p.id)}>
            {p.label}
          </Chip>
        ))}
        <span className="eyebrow ml-3 mr-1">ver</span>
        {FILTERS.map((f) => (
          <Chip key={f.id} active={filter === f.id} onClick={() => setFilter(f.id)} title={f.hint}>
            {f.label}
          </Chip>
        ))}
        <span className="eyebrow ml-3 mr-1">ciudades</span>
        <Chip active={includeCoarse} onClick={() => setIncludeCoarse((v) => !v)} title="Unir en el recorrido los lugares que son una ciudad o un país (viajes)">
          {includeCoarse ? "unidas al recorrido" : "solo como punto"}
        </Chip>
        <span className="ml-auto text-xs text-muted-foreground">
          {range.from} → {range.to} · {stopsTotal} paradas · {days.length} días · {places.length} lugares
          {coarseTotal > 0 ? ` · ${coarseTotal} en ciudad/país` : ""}
        </span>
        <button
          type="button"
          onClick={() => void recompute()}
          disabled={recomputing}
          title="Recalcula los tramos de hoy y mañana con Maps (carro con tráfico y transporte público). Solo pide los viajes cuya caché venció."
          className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:text-foreground disabled:opacity-60"
        >
          {recomputing ? <Loader2 className="size-3 animate-spin" /> : <RefreshCw className="size-3" />}
          Recalcular rutas{plan ? ` (${plan.horizonDays === 1 ? "hoy" : `hoy + ${plan.horizonDays - 1}`})` : ""}
        </button>
      </div>

      {error ? <ErrorState title="No se pudo cargar el mapa" detail={error} /> : null}

      <div className="grid gap-4 lg:grid-cols-3">
        <Panel className="overflow-hidden lg:col-span-2">
          <div className="h-[70vh] min-h-[420px]">
            <MapContainer center={[4.65, -74.08]} zoom={12} scrollWheelZoom className="h-full w-full">
              <TileLayer url={TILES} attribution={ATTRIBUTION} maxZoom={19} />
              <FitBounds points={focusPoints} />
              {days.flatMap((d, i) => {
                const past = isPastDay(d.date, today)
                const dim = selectedDay != null && selectedDay !== d.date
                const selected = selectedDay === d.date
                return daySegments(d, includeCoarse).map((seg) => {
                  const { kind, path } = segmentPath(seg, data?.shapes ?? {})
                  const straight = kind !== "ruta"
                  const why =
                    kind === "vuelo"
                      ? " · vuelo / otra ciudad"
                      : kind === "recta"
                        ? " · sin ruta por calles"
                        : kind === "pendiente"
                          ? " · trazado pendiente"
                          : ""
                  return (
                    <Polyline
                      key={`${d.date}-${shapeKey(seg)}-${seg.from.eventId}`}
                      positions={path}
                      pathOptions={{
                        color: dayColor(i),
                        weight: straight ? (selected ? 3 : 2) : selected ? 5 : 3,
                        opacity: dim ? 0.15 : straight ? 0.6 : 0.85,
                        // Por calles: pasado continuo, futuro punteado. Una recta (vuelo, ciudad,
                        // sin ruta) va siempre a trazos largos: no es un camino, es un salto.
                        dashArray: straight ? "2 10" : past ? undefined : "6 8",
                        lineCap: "round",
                      }}
                      eventHandlers={{ click: () => setSelectedDay(d.date) }}
                    >
                      <Tooltip sticky>
                        <div className="text-xs">
                          <div className="font-medium capitalize">{dayLabel(d.date)}</div>
                          <div className="text-muted-foreground">
                            {seg.from.placeName} → {seg.to.placeName}
                            {why}
                          </div>
                        </div>
                      </Tooltip>
                    </Polyline>
                  )
                })
              })}
              {routeLegs.flatMap((leg) =>
                legPaths(leg).map(({ mode, path, recommended }) => (
                  <Polyline
                    key={`${leg.eventId}-${leg.date}-${mode}`}
                    positions={path}
                    pathOptions={{
                      color: ROUTE_COLORS[mode] ?? "#888",
                      weight: recommended ? 4 : 2.5,
                      opacity: recommended ? 0.9 : 0.5,
                      dashArray: mode === "transit" ? "1 7" : undefined,
                      lineCap: "round",
                    }}
                  >
                    <Tooltip sticky>
                      <div className="text-xs">
                        <div className="font-medium">{leg.title}</div>
                        <div className="text-muted-foreground">{legLine(leg)}</div>
                      </div>
                    </Tooltip>
                  </Polyline>
                )),
              )}
              {places.map((p) => {
                const anchor = p.source === "ancla"
                const color = anchor ? ANCHOR_COLOR : p.coarse ? COARSE_COLOR : PLACE_COLOR
                return (
                  <CircleMarker
                    key={p.id}
                    center={[p.lat, p.lng]}
                    radius={anchor ? 9 : visitRadius(p.visits)}
                    pathOptions={{
                      color,
                      weight: anchor ? 3 : 2,
                      fillColor: color,
                      fillOpacity: p.coarse ? 0 : 0.55,
                      dashArray: p.coarse ? "3 3" : undefined,
                    }}
                  >
                    <Tooltip direction="top" offset={[0, -6]}>
                      <div className="text-xs">
                        <div className="font-medium">
                          {p.name}
                          {anchor ? " · ancla" : ""}
                          {p.coarse ? " · ciudad/país" : ""}
                        </div>
                        {p.address ? <div className="text-muted-foreground">{p.address}</div> : null}
                        <div className="text-muted-foreground">
                          {p.visits === 0 ? "sin compromisos en el rango" : `${p.visits} ${p.visits === 1 ? "compromiso" : "compromisos"}`}
                        </div>
                      </div>
                    </Tooltip>
                  </CircleMarker>
                )
              })}
            </MapContainer>
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-border px-3 py-2 text-[11px] text-muted-foreground">
            <span>
              <span className="inline-block size-2.5 rounded-full align-middle" style={{ background: PLACE_COLOR }} /> lugar (el tamaño = cuántas veces)
            </span>
            <span>
              <span className="inline-block size-2.5 rounded-full border-2 align-middle" style={{ borderColor: ANCHOR_COLOR }} /> ancla (casa, universidad)
            </span>
            <span>
              <span className="inline-block size-2.5 rounded-full border border-dashed align-middle" style={{ borderColor: COARSE_COLOR }} /> ciudad/país
            </span>
            <span>
              <span className="inline-block h-0.5 w-5 align-middle" style={{ background: "#555" }} /> recorrido pasado
            </span>
            <span>
              <span className="inline-block h-0.5 w-5 border-t-2 border-dashed align-middle" style={{ borderColor: "#555" }} /> futuro
            </span>
            <span title="Vuelo u otra ciudad, ciudad/país, o un par sin ruta por calles">
              <span className="inline-block h-0.5 w-5 border-t-2 border-dotted align-middle" style={{ borderColor: "#555" }} /> salto (vuelo / sin ruta)
            </span>
            <span>
              <span className="inline-block h-1 w-5 rounded align-middle" style={{ background: ROUTE_COLORS.uber }} /> ruta en carro
            </span>
            <span>
              <span className="inline-block h-0.5 w-5 border-t-2 border-dotted align-middle" style={{ borderColor: ROUTE_COLORS.transit }} /> ruta en bus
            </span>
          </div>
        </Panel>

        <Panel>
          <PanelHeader title="Recorridos" sub="Un día por fila; clic para encuadrar y resaltar." />
          <PanelBody className="max-h-[70vh] overflow-y-auto p-0">
            {loading && !data ? (
              <div className="p-4 text-sm text-muted-foreground">Cargando…</div>
            ) : days.length === 0 ? (
              <EmptyState
                icon={<MapPinned className="size-5" />}
                title="Sin recorridos en este rango"
                hint="Solo cuentan los compromisos con un lugar resuelto. Revisá la cobertura con «memex-geo places coverage» y creá las anclas o alias que falten."
                className="m-3"
              />
            ) : (
              <ul className="divide-y divide-border">
                {days.map((d, i) => {
                  const active = selectedDay === d.date
                  const past = isPastDay(d.date, today)
                  return (
                    <li key={d.date}>
                      <button
                        type="button"
                        onClick={() => setSelectedDay(active ? null : d.date)}
                        className={cn("w-full px-3 py-2 text-left transition-colors hover:bg-muted/50", active && "bg-muted/70")}
                      >
                        <div className="flex items-center gap-2 text-sm">
                          <span className="inline-block size-2.5 shrink-0 rounded-full" style={{ background: dayColor(i) }} />
                          <span className="font-medium capitalize">{dayLabel(d.date)}</span>
                          <span className="ml-auto text-xs text-muted-foreground">
                            {d.stops.length} {d.stops.length === 1 ? "parada" : "paradas"}
                            {past ? "" : " · futuro"}
                          </span>
                        </div>
                        <ol className="mt-1 space-y-0.5 pl-4 text-xs text-muted-foreground">
                          {d.stops.map((s) => {
                            const lg = legs.get(`${s.eventId}-${d.date}`)
                            const showLeg = lg && lg.kind !== "mismo_lugar" && lg.kind !== "grueso"
                            return (
                              <li key={s.eventId} title={`${stopLabel(s)} — ${s.placeName}${s.placeAddress ? ` (${s.placeAddress})` : ""}`}>
                                <div className="truncate">
                                  {stopLabel(s)} <span className="text-foreground/70">→ {s.placeName}</span>
                                  {s.coarse ? " (ciudad/país)" : ""}
                                </div>
                                {showLeg ? (
                                  <div className={cn("truncate pl-3 text-[11px]", LEG_TONE_CLASS[legTone(lg)])} title={legLine(lg)}>
                                    ↳ {legLine(lg)}
                                  </div>
                                ) : null}
                              </li>
                            )
                          })}
                        </ol>
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
          </PanelBody>
        </Panel>
      </div>
    </div>
  )
}
