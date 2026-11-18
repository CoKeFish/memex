// Consola: PREPARATIVOS (vista de depuración). La misma lista que ve la app (tareas PARA un evento,
// más lo que generan las reglas), con lo que hace falta para entender de dónde salió cada uno:
// origen, fuente (mensaje o página oficial), regla que lo generó, y cuándo avisa. Arriba, las
// cuatro fuentes y en qué estado está cada una.
import { useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { ClipboardCheck, ExternalLink } from "lucide-react"
import { PageHeader } from "@/components/common/page-header"
import { Panel, PanelBody, PanelHeader } from "@/components/common/panel"
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/data-state"
import { Badge } from "@/components/ui/badge"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { reglasPreparativos, usePreparativosVersion } from "@/data/preparativos"
import { hoyIso } from "@/cliente/dias"
import { usePreparativos } from "@/cliente/usePreparativos"
import { MOMENTO_LABEL, ORIGEN_HINT, ORIGEN_LABEL, type Origen } from "@/lib/preparativos"
import { cn } from "@/lib/utils"

const ORIGENES: Origen[] = ["manual", "regla", "correo", "investigado"]

const FUENTES: { origen: Origen; como: string; estado: string }[] = [
  {
    origen: "manual",
    como: "El dueño anota una tarea PARA un evento (el asistente: «recuérdame llevar la cédula a la cita»; memex-tareas add --para-evento).",
    estado: "listo: tarea con evento y momento",
  },
  {
    origen: "regla",
    como: "Una regla del dueño («cada clase de inglés: cargar la tablet la noche antes») genera uno por ocurrencia.",
    estado: "vista previa: reglas y marcas en el dispositivo",
  },
  {
    origen: "correo",
    como: "La extracción ata al evento las tareas que salen del mismo mensaje y vencen a más tardar ese día (los dos documentos del examen).",
    estado: "listo: regla determinista, sin LLM",
  },
  {
    origen: "investigado",
    como: "La investigación web busca requisitos en fuentes oficiales (check-in, documentos del examen) y los deja como tareas del evento.",
    estado: "por hacer (el origen ya existe en tareas)",
  },
]

export function PreparativosConsolaPage() {
  usePreparativosVersion()
  const { items, error, reload } = usePreparativos()
  const [origen, setOrigen] = useState<Origen | "todos">("todos")
  const hoy = hoyIso()
  const reglas = reglasPreparativos()

  const conteo = useMemo(() => {
    const c = Object.fromEntries(ORIGENES.map((o) => [o, 0])) as Record<Origen, number>
    for (const p of items ?? []) c[p.origen] += 1
    return c
  }, [items])
  const filas = (items ?? []).filter((p) => origen === "todos" || p.origen === origen)

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Dominios"
        title="Preparativos"
        description="Lo que hay que hacer antes de cada evento (tareas que pertenecen al evento), de dónde salió y cuándo avisa. Solo las reglas siguen en vista previa (en este navegador)."
        actions={
          <Link to="/app/preparativos" className="text-sm text-primary hover:underline">
            Ver en la app
          </Link>
        }
      />

      <Panel>
        <PanelHeader title="Cómo se arma" sub="Cuatro fuentes alimentan la misma lista; la app las muestra igual." />
        <PanelBody>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
            {FUENTES.map((f) => (
              <div key={f.origen} className="rounded-md border p-3 text-sm">
                <div className="mb-1 flex items-center justify-between gap-2">
                  <span className="font-medium">{ORIGEN_LABEL[f.origen]}</span>
                  <span className="font-mono text-xs text-muted-foreground tabular-nums">{conteo[f.origen]}</span>
                </div>
                <p className="text-muted-foreground">{f.como}</p>
                <p className="mt-2 text-xs text-muted-foreground">Estado: {f.estado}</p>
              </div>
            ))}
          </div>
        </PanelBody>
      </Panel>

      <Panel>
        <PanelHeader
          title="Preparativos"
          sub={items ? `${filas.length} de ${items.length}` : undefined}
          right={
            <div className="flex flex-wrap gap-1">
              {(["todos", ...ORIGENES] as const).map((o) => (
                <button
                  key={o}
                  type="button"
                  onClick={() => setOrigen(o)}
                  className={cn(
                    "rounded-md border px-2 py-0.5 text-xs",
                    origen === o ? "bg-accent font-medium" : "text-muted-foreground",
                  )}
                >
                  {o === "todos" ? "Todos" : ORIGEN_LABEL[o]}
                </button>
              ))}
            </div>
          }
        />
        <PanelBody className="p-0">
          {error ? (
            <ErrorState detail={error} onRetry={reload} />
          ) : !items ? (
            <TableSkeleton rows={6} cols={6} />
          ) : filas.length === 0 ? (
            <EmptyState icon={<ClipboardCheck className="size-5" />} title="Sin preparativos" />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Preparativo</TableHead>
                  <TableHead>Para</TableHead>
                  <TableHead>Avisa</TableHead>
                  <TableHead>Origen</TableHead>
                  <TableHead>Evidencia / fuente</TableHead>
                  <TableHead className="text-right">Conf.</TableHead>
                  <TableHead>Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filas.map((p) => (
                  <TableRow key={p.id}>
                    <TableCell className="max-w-[16rem] font-medium whitespace-normal">{p.texto}</TableCell>
                    <TableCell className="max-w-[14rem] whitespace-normal">
                      <span className="text-muted-foreground">evento </span>
                      <Link to="/calendario" className="hover:underline">
                        {p.para.titulo}
                      </Link>
                      <div className="font-mono text-xs text-muted-foreground">
                        {p.para.dia}
                        {p.para.hora ? ` ${p.para.hora}` : ""}
                      </div>
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      <div className="font-mono text-xs">{p.avisarEn.slice(0, 16).replace("T", " ")}</div>
                      <div className="text-xs text-muted-foreground">{MOMENTO_LABEL[p.momento]}</div>
                    </TableCell>
                    <TableCell>
                      <Badge variant="outline" title={ORIGEN_HINT[p.origen]}>
                        {ORIGEN_LABEL[p.origen]}
                      </Badge>
                      {p.reglaId ? (
                        <div className="mt-1 font-mono text-xs text-muted-foreground">{p.reglaId}</div>
                      ) : null}
                    </TableCell>
                    <TableCell className="max-w-[20rem] text-xs whitespace-normal">
                      {p.evidencia ? <q className="text-muted-foreground">{p.evidencia}</q> : null}
                      <div className="mt-1 flex flex-wrap gap-2">
                        {(p.fuenteInboxIds ?? []).map((id) => (
                          <Link key={id} to={`/datos/${id}`} className="font-mono text-primary hover:underline">
                            inbox #{id}
                          </Link>
                        ))}
                        {p.fuenteUrl ? (
                          <a
                            href={p.fuenteUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-primary hover:underline"
                          >
                            fuente <ExternalLink className="size-3" />
                          </a>
                        ) : null}
                      </div>
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs tabular-nums">
                      {p.confianza != null ? p.confianza.toFixed(2) : "—"}
                    </TableCell>
                    <TableCell>
                      <Badge variant={p.estado === "listo" ? "default" : "outline"}>{p.estado}</Badge>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </PanelBody>
      </Panel>

      <Panel>
        <PanelHeader title="Reglas" sub="Generan un preparativo por cada ocurrencia que coincide." />
        <PanelBody className="p-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Id</TableHead>
                <TableHead>Preparativo</TableHead>
                <TableHead>Coincide con</TableHead>
                <TableHead>Momento</TableHead>
                <TableHead>Activa</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {reglas.map((r) => (
                <TableRow key={r.id}>
                  <TableCell className="font-mono text-xs">{r.id}</TableCell>
                  <TableCell>{r.texto}</TableCell>
                  <TableCell>
                    <code className="text-xs">título ∋ «{r.coincide}»</code>
                  </TableCell>
                  <TableCell>{MOMENTO_LABEL[r.momento]}</TableCell>
                  <TableCell>{r.activa ? "sí" : "no"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <p className="px-4 py-3 text-xs text-muted-foreground">Hoy: {hoy}. Horizonte: 14 días.</p>
        </PanelBody>
      </Panel>
    </div>
  )
}
