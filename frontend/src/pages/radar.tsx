// /radar — lo que quizás te interese pero no está confirmado: eventos anunciados con fecha y
// ofertas de quien ya te escribe cosas relevantes. Nada de acá es un compromiso tuyo hasta que
// digas «me interesa» (pasa a provisional y entra a «Mis eventos»). «Descartar» solo lo esconde.

import { useState } from "react"
import { Link } from "react-router-dom"
import { toast } from "sonner"
import { CalendarPlus, ExternalLink, EyeOff, MapPin, Radar as RadarIcon } from "lucide-react"
import { PageHeader } from "@/components/common/page-header"
import { Panel, PanelBody, PanelHeader } from "@/components/common/panel"
import { EmptyState, ErrorState } from "@/components/common/data-state"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  fetchRadar,
  radarDescartar,
  radarInteresa,
  type RadarAnuncio,
  type RadarOferta,
} from "@/data"
import { ApiError } from "@/lib/api"
import { useAsync } from "@/lib/use-async"

function errMsg(e: unknown): string {
  if (e instanceof ApiError) return e.message
  return e instanceof Error ? e.message : String(e)
}

function dayLabel(iso: string): string {
  const d = new Date(`${iso}T12:00:00`)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString("es-CO", { weekday: "long", day: "numeric", month: "long" })
}

function hhmm(t: string | null): string {
  return t ? t.slice(0, 5) : ""
}

function whenLabel(a: RadarAnuncio): string {
  const time = a.startTime ? `${hhmm(a.startTime)}${a.endTime ? `–${hhmm(a.endTime)}` : ""}` : "todo el día"
  const range = a.endsOn && a.endsOn !== a.startsOn ? ` · hasta el ${a.endsOn}` : ""
  return `${time}${range}`
}

function groupByDay(items: RadarAnuncio[]): [string, RadarAnuncio[]][] {
  const map = new Map<string, RadarAnuncio[]>()
  for (const a of items) {
    const list = map.get(a.startsOn) ?? []
    list.push(a)
    map.set(a.startsOn, list)
  }
  return [...map.entries()]
}

const DIAS_OPTS = [14, 30, 45, 90]

export function RadarPage() {
  const [dias, setDias] = useState(45)
  const st = useAsync(() => fetchRadar({ dias }), [dias])
  const [busy, setBusy] = useState<string | null>(null)

  async function act(key: string, label: string, fn: () => Promise<void>): Promise<void> {
    setBusy(key)
    try {
      await fn()
      toast.success(label)
      st.reload()
    } catch (e) {
      toast.error(`${label}: ${errMsg(e)}`)
    } finally {
      setBusy(null)
    }
  }

  const anuncios = st.data?.anuncios ?? []
  const ofertas = st.data?.ofertas ?? []

  return (
    <div>
      <PageHeader
        eyebrow="Dominios"
        title="Radar"
        description="Lo que quizás te interese pero no está confirmado. Nada de esto es un compromiso tuyo: «me interesa» lo pasa a tus eventos; «descartar» solo lo esconde."
        actions={
          <div className="flex flex-wrap items-center gap-1">
            {DIAS_OPTS.map((d) => (
              <Button
                key={d}
                size="sm"
                variant={d === dias ? "default" : "ghost"}
                onClick={() => setDias(d)}
              >
                {d} días
              </Button>
            ))}
          </div>
        }
      />

      {st.error && <ErrorState detail={st.error} onRetry={st.reload} />}

      {/* `min-w-0` en cada columna: sin eso, un título o URL larga fuerza el ancho de la
          columna y la página se sale de la pantalla (los hijos de un grid no encogen solos). */}
      <div className="grid min-w-0 gap-5 xl:grid-cols-[3fr_2fr]">
        <Panel className="min-w-0">
          <PanelHeader
            title="Eventos anunciados"
            sub={`Convocatorias, charlas y ferias con fecha que llegaron por correo · próximos ${dias} días`}
          />
          <PanelBody>
            {!st.loading && anuncios.length === 0 ? (
              <EmptyState
                title="Nada anunciado en este horizonte"
                hint="Cuando un correo anuncie un evento con fecha, aparece acá."
              />
            ) : (
              <div className="grid gap-4">
                {groupByDay(anuncios).map(([day, items]) => (
                  <div key={day}>
                    <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      {dayLabel(day)}
                    </p>
                    <ul className="grid gap-2">
                      {items.map((a) => (
                        <li key={a.id} className="min-w-0 overflow-hidden rounded-md border border-border p-3">
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="min-w-0 flex-1 basis-64 [overflow-wrap:anywhere]">
                              <p className="text-sm font-medium">{a.title}</p>
                              <p className="mt-0.5 text-xs text-muted-foreground">
                                {whenLabel(a)}
                                {a.location && (
                                  <>
                                    {" · "}
                                    <MapPin className="inline size-3" /> {a.location}
                                  </>
                                )}
                                {a.remitente && <> · lo anunció {a.remitente}</>}
                              </p>
                              {a.description && (
                                <p className="mt-1 line-clamp-2 text-xs text-foreground/75">{a.description}</p>
                              )}
                            </div>
                            <div className="flex shrink-0 flex-wrap items-center gap-1">
                              {a.inboxIds[0] !== undefined && (
                                <Button asChild size="sm" variant="ghost" title="Ver el correo">
                                  <Link to={`/datos/${a.inboxIds[0]}`}>
                                    <ExternalLink className="size-3.5" />
                                  </Link>
                                </Button>
                              )}
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={busy !== null}
                                onClick={() =>
                                  void act(`d-${a.id}`, "Descartado", () => radarDescartar("anuncio", a.id))
                                }
                              >
                                <EyeOff className="size-3.5" /> Descartar
                              </Button>
                              <Button
                                size="sm"
                                disabled={busy !== null}
                                onClick={() =>
                                  void act(`i-${a.id}`, "Pasó a tus eventos (provisional)", () =>
                                    radarInteresa(a.id),
                                  )
                                }
                              >
                                <CalendarPlus className="size-3.5" /> Me interesa
                              </Button>
                            </div>
                          </div>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            )}
          </PanelBody>
        </Panel>

        <Panel className="min-w-0">
          <PanelHeader
            title="Ofertas y descuentos"
            sub={`De quien ya te escribe cosas relevantes, o marcadas por el gate · últimos ${st.data?.diasOfertas ?? 30} días`}
          />
          <PanelBody>
            {!st.loading && ofertas.length === 0 ? (
              <EmptyState
                title="Sin ofertas por ahora"
                hint="El juez etiqueta cada correo nuevo; las ofertas de remitentes con los que ya tratas aparecen acá."
              />
            ) : (
              <ul className="grid gap-2">
                {ofertas.map((o: RadarOferta) => (
                  <li key={o.inboxId} className="min-w-0 overflow-hidden rounded-md border border-border p-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                        <p className="text-xs text-muted-foreground">
                          {o.sender} · {new Date(o.occurredAt).toLocaleDateString("es-CO", { day: "numeric", month: "short" })}
                          {o.relevant && (
                            <Badge variant="secondary" className="ml-2">
                              relevante
                            </Badge>
                          )}
                        </p>
                        <p className="text-sm font-medium">{o.subject || "(sin asunto)"}</p>
                        {o.snippet && <p className="mt-1 line-clamp-2 text-xs text-foreground/75">{o.snippet}</p>}
                        <p className="mt-1 text-[11px] text-muted-foreground">{o.motivo}</p>
                      </div>
                      <div className="flex shrink-0 items-center gap-1">
                        <Button asChild size="sm" variant="ghost" title="Ver el correo">
                          <Link to={`/datos/${o.inboxId}`}>
                            <ExternalLink className="size-3.5" />
                          </Link>
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={busy !== null}
                          onClick={() =>
                            void act(`o-${o.inboxId}`, "Descartada", () => radarDescartar("oferta", o.inboxId))
                          }
                        >
                          <EyeOff className="size-3.5" />
                        </Button>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </PanelBody>
        </Panel>
      </div>

      <p className="mt-4 inline-flex items-center gap-1 text-xs text-muted-foreground">
        <RadarIcon className="size-3" /> Los anuncios salen del calendario (estado «anuncio»); las ofertas, de la
        etiqueta del juez de relevancia. Lo descartado se puede volver a ver quitando el descarte por la API.
      </p>
    </div>
  )
}
