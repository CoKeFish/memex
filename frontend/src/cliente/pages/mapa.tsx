// «Mapa» en la app: dónde estás ahora (lo último que mandó el celular) y a dónde tenés que ir hoy,
// mañana o esta semana según el calendario, con el recorrido entre lugares y las rutas del plan
// del día (carro o bus). Debajo, las paradas en orden: tocar una centra el mapa en ella. La consola
// (/mapa) tiene la versión técnica con rangos, filtros y recálculo de rutas.
import { useEffect, useMemo, useState } from "react"
import { Circle, CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet"
import "leaflet/dist/leaflet.css"
import { Crosshair, LocateFixed, MapPin } from "lucide-react"
import { toast } from "sonner"
import { fetchGeoMap, fetchUltimaUbicacion, type GeoMapStop } from "@/data/geo"
import { fetchTransportPlanHorizon } from "@/data/transport"
import { boundsOf, daySegments, filterDays, hhmm, segmentPath, shapeKey, type LatLng } from "@/lib/mapa"
import { legLine, legPaths, legsByEvent } from "@/lib/transport"
import { useAsync } from "@/lib/use-async"
import { cn } from "@/lib/utils"
import { startTracking, useTracking } from "@/mobile/tracking"
import { hoyIso, nombreDia, sumarDias } from "../dias"
import { usePantalla } from "../pantalla"
import { useRecarga } from "../recarga"
import { Cargando, ErrorCarga, Lista, Seccion, Vacio } from "../ui"

const TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
const COLOR_PARADA = "#e8541e"
const COLOR_ANCLA = "#7a5cff"
const COLOR_YO = "#2f6bff"
const COLOR_RUTA: Record<string, string> = { uber: "#e0862a", transit: "#2e9a5c" }

type Rango = "hoy" | "manana" | "semana"
const RANGOS: { id: Rango; label: string }[] = [
  { id: "hoy", label: "Hoy" },
  { id: "manana", label: "Mañana" },
  { id: "semana", label: "Esta semana" },
]

function desdeHasta(r: Rango, hoy: string): { desde: string; hasta: string } {
  if (r === "hoy") return { desde: hoy, hasta: hoy }
  if (r === "manana") return { desde: sumarDias(hoy, 1), hasta: sumarDias(hoy, 1) }
  return { desde: hoy, hasta: sumarDias(hoy, 6) }
}

/** Prender el envío de la ubicación sin ir a la consola: en el celular, el mapa necesita saber
 * dónde estás (antes el interruptor vivía solo en /celular y nunca se prendió). */
function MiUbicacion() {
  const t = useTracking()
  const [prendiendo, setPrendiendo] = useState(false)
  if (!t.supported) return null
  if (t.active) {
    return (
      <p className="flex items-center gap-1.5 text-[13px] font-semibold">
        <LocateFixed className="size-4 shrink-0 text-c-azul" aria-hidden />
        Mandando tu ubicación
        {t.lastSentAt ? ` · último envío ${hace(t.lastSentAt)}` : ""}
        {t.pending > 0 ? ` · ${t.pending} esperando señal` : ""}
        {t.error ? ` · ${t.error}` : ""}
      </p>
    )
  }
  return (
    <div className="c-caja flex items-center gap-3 bg-c-amarillo px-4 py-3 text-c-sobre">
      <p className="min-w-0 flex-1 text-[15px] leading-snug font-semibold">
        Para verte en el mapa y avisarte cuándo salir, prende el envío de tu ubicación. Android te va a pedir permiso:
        elige «todo el tiempo».
      </p>
      <button
        type="button"
        disabled={prendiendo}
        onClick={() => {
          setPrendiendo(true)
          startTracking()
            .catch((e: unknown) => toast.error(`No se pudo prender: ${e instanceof Error ? e.message : String(e)}`))
            .finally(() => setPrendiendo(false))
        }}
        className="c-boton h-11 shrink-0 bg-c-sup px-3 text-[15px] font-extrabold text-c-tinta disabled:opacity-50"
      >
        Prender
      </button>
    </div>
  )
}

function hace(iso: string): string {
  const min = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  if (min < 2) return "ahora"
  if (min < 60) return `hace ${min} min`
  const h = Math.round(min / 60)
  return h < 24 ? `hace ${h} h` : `hace ${Math.round(h / 24)} días`
}

/** Encuadra lo visible; con `foco`, vuela a ese punto. */
function Encuadre({ puntos, foco }: { puntos: LatLng[]; foco: LatLng | null }) {
  const map = useMap()
  useEffect(() => {
    if (foco) {
      map.flyTo(foco, 16, { duration: 0.6 })
      return
    }
    const b = boundsOf(puntos)
    if (!b) return
    if (b[0][0] === b[1][0] && b[0][1] === b[1][1]) map.setView(b[0], 15)
    else map.fitBounds(b, { padding: [36, 36], maxZoom: 16 })
  }, [map, puntos, foco])
  return null
}

export function MapaAppPage() {
  const hoy = hoyIso()
  const { version } = useRecarga()
  const [rango, setRango] = useState<Rango>("hoy")
  const [foco, setFoco] = useState<LatLng | null>(null)
  const { desde, hasta } = desdeHasta(rango, hoy)
  const mapa = useAsync(() => fetchGeoMap(desde, hasta), [desde, hasta, version])
  const yo = useAsync(fetchUltimaUbicacion, [version])
  const plan = useAsync(() => fetchTransportPlanHorizon(hoy), [hoy, version])
  const legs = useMemo(() => legsByEvent(plan.data?.legs ?? []), [plan.data])

  // Solo lo propio: una convocatoria no es un sitio al que haya que ir, y menos una en otra ciudad.
  const dias = useMemo(() => filterDays(mapa.data?.days ?? [], "mios"), [mapa.data])
  const anclas = useMemo(() => (mapa.data?.places ?? []).filter((p) => p.source === "ancla"), [mapa.data])
  const rutas = (plan.data?.legs ?? []).filter((l) => l.date >= desde && l.date <= hasta)
  const puntos = useMemo<LatLng[]>(() => {
    const ps: LatLng[] = dias.flatMap((d) => d.stops.filter((s) => !s.coarse).map((s): LatLng => [s.lat, s.lng]))
    if (yo.data) ps.push([yo.data.lat, yo.data.lng])
    return ps.length > 0 ? ps : anclas.map((a): LatLng => [a.lat, a.lng])
  }, [dias, yo.data, anclas])

  usePantalla(
    useMemo(() => {
      const lineas = dias.flatMap((d) => [
        `${nombreDia(d.date, hoy)}:`,
        ...d.stops.map(
          (s) => `- ${hhmm(s.startTime) || "todo el día"} «${s.title}» en ${s.placeName} (evento ${s.eventId})`,
        ),
      ])
      return `el mapa (${RANGOS.find((r) => r.id === rango)?.label.toLowerCase()})${lineas.length ? `:\n${lineas.join("\n")}` : ""}`
    }, [dias, hoy, rango]),
  )

  const centrar = (p: LatLng) => {
    setFoco(p)
    window.scrollTo({ top: 0, behavior: "smooth" })
  }

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-[32px] leading-none font-black tracking-tight">Mapa</h1>
        <div className="c-caja grid grid-cols-3 gap-1 bg-c-sup p-1 text-[14px]" role="group" aria-label="Qué días">
          {RANGOS.map((r) => (
            <button
              key={r.id}
              type="button"
              aria-pressed={rango === r.id}
              onClick={() => {
                setFoco(null)
                setRango(r.id)
              }}
              className={cn(
                "h-9 rounded-[4px] border-2 px-2.5 font-bold whitespace-nowrap",
                rango === r.id ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent text-c-tenue",
              )}
            >
              {r.label}
            </button>
          ))}
        </div>
      </header>

      <div className="c-caja relative overflow-hidden bg-c-sup">
        <div className="h-[52svh] min-h-[320px]">
          <MapContainer center={[4.65, -74.08]} zoom={12} scrollWheelZoom className="h-full w-full">
            <TileLayer url={TILES} attribution={ATTRIBUTION} maxZoom={19} />
            <Encuadre puntos={puntos} foco={foco} />
            {dias.flatMap((d) =>
              daySegments(d, false).map((seg) => {
                const { kind, path } = segmentPath(seg, mapa.data?.shapes ?? {})
                return (
                  <Polyline
                    key={`${d.date}-${shapeKey(seg)}-${seg.from.eventId}`}
                    positions={path}
                    pathOptions={{
                      color: COLOR_PARADA,
                      weight: kind === "ruta" ? 4 : 2,
                      opacity: 0.7,
                      dashArray: kind === "ruta" ? undefined : "2 10",
                      lineCap: "round",
                    }}
                  />
                )
              }),
            )}
            {rutas.flatMap((leg) =>
              legPaths(leg).map(({ mode, path, recommended }) => (
                <Polyline
                  key={`${leg.eventId}-${leg.date}-${mode}`}
                  positions={path}
                  pathOptions={{
                    color: COLOR_RUTA[mode] ?? "#888",
                    weight: recommended ? 5 : 3,
                    opacity: recommended ? 0.9 : 0.5,
                    dashArray: mode === "transit" ? "1 8" : undefined,
                    lineCap: "round",
                  }}
                >
                  <Tooltip sticky>{`${leg.title}: ${legLine(leg)}`}</Tooltip>
                </Polyline>
              )),
            )}
            {anclas.map((a) => (
              <CircleMarker
                key={`a-${a.id}`}
                center={[a.lat, a.lng]}
                radius={8}
                pathOptions={{ color: COLOR_ANCLA, weight: 3, fillColor: COLOR_ANCLA, fillOpacity: 0.35 }}
              >
                <Tooltip direction="top" offset={[0, -6]}>
                  {a.name}
                </Tooltip>
              </CircleMarker>
            ))}
            {dias.flatMap((d) =>
              d.stops
                .filter((s) => !s.coarse)
                .map((s) => (
                  <CircleMarker
                    key={`s-${d.date}-${s.eventId}`}
                    center={[s.lat, s.lng]}
                    radius={9}
                    pathOptions={{ color: "#1a1a1a", weight: 2.5, fillColor: COLOR_PARADA, fillOpacity: 0.9 }}
                  >
                    <Tooltip direction="top" offset={[0, -8]}>
                      {`${hhmm(s.startTime) || "Todo el día"} · ${s.title}`}
                    </Tooltip>
                  </CircleMarker>
                )),
            )}
            {yo.data ? (
              <>
                {yo.data.precisionM ? (
                  <Circle
                    center={[yo.data.lat, yo.data.lng]}
                    radius={yo.data.precisionM}
                    pathOptions={{ color: COLOR_YO, weight: 1, fillColor: COLOR_YO, fillOpacity: 0.12 }}
                  />
                ) : null}
                <CircleMarker
                  center={[yo.data.lat, yo.data.lng]}
                  radius={8}
                  pathOptions={{ color: "#ffffff", weight: 3, fillColor: COLOR_YO, fillOpacity: 1 }}
                >
                  <Tooltip direction="top" offset={[0, -8]}>
                    {`Estás acá (${hace(yo.data.capturadaEn)})`}
                  </Tooltip>
                </CircleMarker>
              </>
            ) : null}
          </MapContainer>
        </div>
        {yo.data ? (
          <button
            type="button"
            onClick={() => yo.data && centrar([yo.data.lat, yo.data.lng])}
            className="c-boton absolute right-3 bottom-3 z-[400] inline-flex h-10 items-center gap-1.5 bg-c-sup px-3 text-[14px] font-extrabold"
          >
            <Crosshair className="size-4" aria-hidden />
            Dónde estoy
          </button>
        ) : null}
      </div>
      <MiUbicacion />
      <p className="text-[13px] font-medium text-c-tenue">
        {yo.data
          ? `Tu ubicación es de ${hace(yo.data.capturadaEn)}, del celular.`
          : "Todavía no llegó tu ubicación del celular."}{" "}
        Los puntos naranjas son tus compromisos con lugar; los morados, tus lugares de siempre.
      </p>

      {mapa.error ? (
        <ErrorCarga mensaje={mapa.error} reintentar={mapa.reload} />
      ) : !mapa.data ? (
        <Cargando filas={3} />
      ) : dias.every((d) => d.stops.length === 0) ? (
        <Vacio>No hay compromisos con lugar en estos días.</Vacio>
      ) : (
        dias
          .filter((d) => d.stops.length > 0)
          .map((d) => (
            <Seccion key={d.date} titulo={nombreDia(d.date, hoy)} cuenta={d.stops.length}>
              <Lista>
                {d.stops.map((s: GeoMapStop) => {
                  const lg = legs.get(`${s.eventId}-${d.date}`)
                  return (
                    <button
                      key={s.eventId}
                      type="button"
                      onClick={() => centrar([s.lat, s.lng])}
                      className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-c-suave"
                    >
                      <span className="c-cond w-14 shrink-0 pt-0.5 text-[18px] font-extrabold">
                        {hhmm(s.startTime) || "Día"}
                      </span>
                      <span className="min-w-0 flex-1 space-y-0.5">
                        <span className="block text-[16px] leading-snug font-bold">{s.title}</span>
                        <span className="flex items-center gap-1 text-[14px] font-medium text-c-tenue">
                          <MapPin className="size-3.5 shrink-0" aria-hidden />
                          <span className="truncate">{s.placeName}</span>
                        </span>
                        {lg && lg.kind !== "mismo_lugar" && lg.kind !== "grueso" ? (
                          <span className="block text-[13px] font-semibold">{legLine(lg)}</span>
                        ) : null}
                      </span>
                    </button>
                  )
                })}
              </Lista>
            </Seccion>
          ))
      )}
    </div>
  )
}
