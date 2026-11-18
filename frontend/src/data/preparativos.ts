// Preparativos: las tareas que son PARA un evento, leídas del módulo de tareas (`/tareas` con
// `para_evento`), más las reglas propias («cada clase de inglés: cargar la tablet»), que por ahora
// viven solo en este dispositivo. Marcar un preparativo del sistema completa (o reabre, o cancela)
// la tarea por la API: una sola verdad, igual en la web y en el celular. Lo de una regla se marca
// acá (localStorage) hasta que las reglas tengan su parte interna.
import { useSyncExternalStore } from "react"
import { destinoDeEvento } from "@/cliente/uber"
import { fetchCalendarEvents } from "@/data/calendar"
import { fetchTareas, setTareaStatus, type TareaStatus } from "@/data/tareas"
import { apiPost } from "@/lib/api"
import {
  avisarEn,
  idPreparativo,
  preparativoDeTarea,
  tareaIdDePreparativo,
  type EstadoPreparativo,
  type Momento,
  type Preparativo,
  type ReglaPreparativo,
} from "@/lib/preparativos"
import type { ConsolidatedEvent } from "@/types/domain"

/** Solo las reglas siguen siendo de vista previa (se guardan en el dispositivo). */
export const REGLAS_SOLO_LOCALES = true

const CLAVE = "memex:preparativos:v1"
const HORIZONTE_DIAS = 14

interface Guardado {
  /** Estados de lo LOCAL (preparativos de reglas); lo del sistema vive en la tarea. */
  estados: Record<string, EstadoPreparativo>
  reglas: ReglaPreparativo[]
}

/** Reglas de ejemplo: lo que el dueño contó que quiere («para mis clases… cargar la tablet»). */
const REGLAS_EJEMPLO: ReglaPreparativo[] = [
  {
    id: "regla-tablet",
    texto: "Poner a cargar la tablet",
    momento: "noche_antes",
    coincide: "Programa Intensivo",
    descripcion: "Cada clase de inglés",
    activa: true,
  },
  {
    id: "regla-tablet-manana",
    texto: "Revisar que la tablet tenga batería",
    momento: "manana",
    coincide: "Programa Intensivo",
    descripcion: "Cada clase de inglés",
    activa: false,
  },
]

function leer(): Guardado {
  try {
    const raw = localStorage.getItem(CLAVE)
    if (raw) {
      const g = JSON.parse(raw) as Partial<Guardado>
      return { estados: g.estados ?? {}, reglas: g.reglas ?? REGLAS_EJEMPLO }
    }
  } catch {
    // sin almacenamiento o dato roto: arranca de cero
  }
  return { estados: {}, reglas: REGLAS_EJEMPLO }
}

let guardado: Guardado = leer()
/** Lo marcado en tareas del sistema que todavía no volvió del servidor: se ve al instante. */
let optimistas: Record<string, EstadoPreparativo> = {}
let version = 0
/** Sube solo cuando cambian las reglas o se agrega algo: lo único que obliga a rearmar la lista. */
let versionReglas = 0
const oyentes = new Set<() => void>()

function avisar() {
  version += 1
  for (const o of oyentes) o()
}

function persistir() {
  try {
    localStorage.setItem(CLAVE, JSON.stringify(guardado))
  } catch {
    // sin almacenamiento: dura esta visita
  }
  avisar()
}

/** Re-render cuando algo cambia (marcar, agregar, reglas). */
export function usePreparativosVersion(): number {
  return useSyncExternalStore(
    (o) => {
      oyentes.add(o)
      return () => oyentes.delete(o)
    },
    () => version,
  )
}

const ESTADO_A_STATUS: Record<EstadoPreparativo, TareaStatus> = {
  pendiente: "pendiente",
  listo: "completada",
  descartado: "cancelada",
}

/** Marca un preparativo. Del sistema: cambia el estado de la tarea (API). De una regla: local. */
export function marcarPreparativo(id: string, estado: EstadoPreparativo): void {
  const tareaId = tareaIdDePreparativo(id)
  if (tareaId === null) {
    guardado = { ...guardado, estados: { ...guardado.estados, [id]: estado } }
    persistir()
    return
  }
  optimistas = { ...optimistas, [id]: estado }
  avisar()
  setTareaStatus(tareaId, ESTADO_A_STATUS[estado]).catch(() => {
    // No se pudo guardar: la casilla vuelve a lo que dice el servidor.
    const resto = { ...optimistas }
    delete resto[id]
    optimistas = resto
    avisar()
  })
}

/** Agrega un preparativo a un evento: una tarea PARA ese evento, con su momento. */
export async function agregarPreparativo(
  texto: string,
  momento: Momento,
  para: Preparativo["para"],
): Promise<Preparativo | null> {
  const r = await apiPost<{ tarea: Parameters<typeof preparativoDeTarea>[0] }>("/tareas", {
    title: texto.trim(),
    due_on: para.dia,
    evento_id: para.id,
    momento,
  })
  versionReglas += 1
  avisar()
  return preparativoDeTarea(r.tarea)
}

export function guardarRegla(r: ReglaPreparativo): void {
  guardado = { ...guardado, reglas: [...guardado.reglas.filter((x) => x.id !== r.id), r] }
  versionReglas += 1
  persistir()
}

export function borrarRegla(id: string): void {
  guardado = { ...guardado, reglas: guardado.reglas.filter((x) => x.id !== id) }
  versionReglas += 1
  persistir()
}

export function reglasPreparativos(): ReglaPreparativo[] {
  return guardado.reglas
}

export function versionDeReglas(): number {
  return versionReglas
}

/** La lista que se ve: lo del sistema con lo marcado al instante, lo de las reglas con lo marcado
 * en este dispositivo. */
export function vistaPreparativos(base: Preparativo[]): Preparativo[] {
  return base
    .map((p) => {
      const estado = tareaIdDePreparativo(p.id) === null ? guardado.estados[p.id] : optimistas[p.id]
      return estado ? { ...p, estado } : p
    })
    .sort((a, b) => (a.avisarEn < b.avisarEn ? -1 : a.avisarEn > b.avisarEn ? 1 : a.texto.localeCompare(b.texto)))
}

function sumarDias(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number)
  return new Date(Date.UTC(y, m - 1, d) + n * 86_400_000).toISOString().slice(0, 10)
}

function hhmm(t: string | null): string | null {
  return t ? t.slice(0, 5) : null
}

/** Los preparativos de los próximos días: las tareas para eventos (hechas o no, desde hoy) y lo que
 * generan las reglas sobre la agenda real. */
export async function fetchPreparativos(hoy: string): Promise<Preparativo[]> {
  const [eventos, tareas] = await Promise.all([
    fetchCalendarEvents(),
    fetchTareas({ status: "all", paraEvento: true, dueAfter: hoy }),
  ])
  // Lo del servidor ya volvió: lo marcado al instante deja de hacer falta.
  optimistas = {}
  const hasta = sumarDias(hoy, HORIZONTE_DIAS)
  const out: Preparativo[] = []
  for (const t of tareas) {
    const p = preparativoDeTarea(t)
    if (p && p.para.dia <= hasta) out.push(conDestino(p, eventos))
  }
  for (const e of eventos) {
    const dia = e.startsOn
    if (dia < hoy || dia > hasta) continue
    if (e.commitment !== "confirmado" && e.commitment !== "provisional") continue
    for (const r of guardado.reglas) {
      if (!r.activa || !e.title.toLowerCase().includes(r.coincide.toLowerCase())) continue
      const para = {
        tipo: "evento" as const,
        id: e.id,
        titulo: e.title,
        dia,
        hora: hhmm(e.startTime),
        destino: destinoDeEvento(e) ?? undefined,
      }
      const id = idPreparativo("evento", e.id, dia, r.texto)
      out.push({
        id,
        texto: r.texto,
        momento: r.momento,
        avisarEn: avisarEn(r.momento, dia, para.hora),
        origen: "regla",
        reglaId: r.id,
        estado: guardado.estados[id] ?? "pendiente",
        para,
      })
    }
  }
  return out.sort((a, b) =>
    a.avisarEn < b.avisarEn ? -1 : a.avisarEn > b.avisarEn ? 1 : a.texto.localeCompare(b.texto),
  )
}

/** Adónde hay que ir, para pedir el carro desde el aviso: del evento, si tiene lugar exacto. */
function conDestino(p: Preparativo, eventos: ConsolidatedEvent[]): Preparativo {
  const e = eventos.find((x) => x.id === p.para.id)
  const destino = e ? destinoDeEvento(e) : null
  return destino ? { ...p, para: { ...p.para, destino } } : p
}
