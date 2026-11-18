// Preparativos (lógica pura, sin React ni red): qué hay que hacer ANTES de algo de la agenda y
// cuándo avisarlo. «Cargar la tablet la noche antes de la clase», «para la cita: llevar la cédula y
// la cuota moderadora».
//
// Un preparativo ES una tarea que pertenece a un evento (el dueño, 2026-10-22: «eso de preparar son
// tareas que pertenecen a eventos»): vive en el módulo de tareas con su evento (`Tarea.evento`) y
// acá se le calcula cuándo avisar. Nace de una de cuatro fuentes: lo marcaste tú, una regla tuya
// («cada clase de inglés…», todavía solo en el dispositivo), lo pide el mensaje que trajo el evento,
// o lo encontró la investigación en la web (requisitos oficiales; módulo por hacer). Esta capa es la
// misma para la app y la consola.
import type { Tarea } from "@/data/tareas"

export type Momento = "dia_antes" | "noche_antes" | "manana" | "al_salir"
/** Lo que pide un mensaje para un evento se alista la noche anterior. */
export const MOMENTO_DEFAULT: Momento = "noche_antes"

export const MOMENTOS: { key: Momento; label: string; hint: string }[] = [
  { key: "dia_antes", label: "El día antes", hint: "a las 18:00 del día anterior" },
  { key: "noche_antes", label: "La noche antes", hint: "a las 21:00 del día anterior" },
  { key: "manana", label: "Esa mañana", hint: "a las 07:00 del mismo día" },
  { key: "al_salir", label: "Al salir", hint: "con la hora de salida (o una hora antes)" },
]

export const MOMENTO_LABEL: Record<Momento, string> = Object.fromEntries(
  MOMENTOS.map((m) => [m.key, m.label]),
) as Record<Momento, string>

export type Origen = "manual" | "regla" | "correo" | "investigado"

export const ORIGEN_LABEL: Record<Origen, string> = {
  manual: "Lo anotaste",
  regla: "Tu regla",
  correo: "Del mensaje",
  investigado: "Investigado",
}

/** Qué dice cada origen en la consola: de dónde salió y con qué se puede verificar. */
export const ORIGEN_HINT: Record<Origen, string> = {
  manual: "el dueño la anotó para este evento (la app o el asistente)",
  regla: "una regla del dueño que aplica a una serie o a un tipo de evento",
  correo: "la pide el mensaje que trajo el evento (citación, confirmación, instrucciones)",
  investigado: "requisito encontrado en fuentes oficiales por la investigación web",
}

export type EstadoPreparativo = "pendiente" | "listo" | "descartado"

export interface Preparativo {
  id: string
  texto: string
  momento: Momento
  /** Cuándo avisa (ISO con zona). */
  avisarEn: string
  origen: Origen
  estado: EstadoPreparativo
  /** El evento (una ocurrencia concreta) al que prepara. */
  para: {
    tipo: "evento"
    id: number
    titulo: string
    dia: string
    hora: string | null
    /** Adónde hay que ir (evento con lugar exacto): para pedir el carro desde el aviso. */
    destino?: { lat: number; lng: number; nombre: string; direccion: string }
  }
  /** Regla que lo generó (origen «regla»). */
  reglaId?: string
  /** Mensajes de donde salió (origen «correo»): para «ver mensaje». */
  fuenteInboxIds?: number[]
  /** Página oficial consultada (origen «investigado»). */
  fuenteUrl?: string
  /** Cita textual que lo justifica (consola). */
  evidencia?: string
  /** 0–1 para lo inferido (correo, investigado); undefined para lo que marcó el dueño. */
  confianza?: number
}

export interface ReglaPreparativo {
  id: string
  texto: string
  momento: Momento
  /** A qué eventos aplica: los que contienen este texto en el título. */
  coincide: string
  /** Cómo se lo muestra a la persona: «Cada clase de inglés». */
  descripcion: string
  activa: boolean
}

function sumarDias(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number)
  return new Date(Date.UTC(y, m - 1, d) + n * 86_400_000).toISOString().slice(0, 10)
}

/** ISO local de Bogotá (-05:00, sin horario de verano). */
function iso(dia: string, hora: string): string {
  return `${dia}T${hora}:00-05:00`
}

function restarMinutos(hora: string, min: number): string {
  const [h, m] = hora.split(":").map(Number)
  const t = Math.max(0, h * 60 + m - min)
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`
}

/** Cuándo avisa un preparativo de algo que pasa `dia` a la `hora` (null = todo el día). `salida` es
 * la hora de salir del plan de viaje, si la hay. */
export function avisarEn(momento: Momento, dia: string, hora: string | null, salida?: string | null): string {
  switch (momento) {
    case "dia_antes":
      return iso(sumarDias(dia, -1), "18:00")
    case "noche_antes":
      return iso(sumarDias(dia, -1), "21:00")
    case "manana":
      return iso(dia, "07:00")
    case "al_salir":
      return iso(dia, salida ?? (hora ? restarMinutos(hora, 60) : "07:00"))
  }
}

export type Ventana = "ahora" | "esta_noche" | "manana" | "luego" | "pasado"

export const VENTANA_TITULO: Record<Ventana, string> = {
  ahora: "Ahora",
  esta_noche: "Esta noche",
  manana: "Mañana",
  luego: "Más adelante",
  pasado: "Ya pasó",
}

/** En qué ventana cae el aviso respecto a `ahora` (ISO): lo que ya tocó y sigue pendiente es
 * «Ahora»; lo de hoy después de las 17:00, «Esta noche»; lo de mañana, «Mañana». */
export function ventana(p: Pick<Preparativo, "avisarEn" | "para">, ahora: string): Ventana {
  const hoy = ahora.slice(0, 10)
  const evento = `${p.para.dia}T${p.para.hora ?? "23:59"}`
  if (evento < ahora.slice(0, 16)) return "pasado"
  const aviso = p.avisarEn.slice(0, 16)
  if (aviso <= ahora.slice(0, 16)) return "ahora"
  const diaAviso = aviso.slice(0, 10)
  if (diaAviso === hoy) return aviso.slice(11, 13) >= "17" ? "esta_noche" : "ahora"
  if (diaAviso === sumarDias(hoy, 1)) return "manana"
  return "luego"
}

/** Agrupa por ventana (en este orden), cada una por hora de aviso. Lo descartado no se lista. */
export function agruparPorVentana(ps: Preparativo[], ahora: string): { ventana: Ventana; items: Preparativo[] }[] {
  const orden: Ventana[] = ["ahora", "esta_noche", "manana", "luego"]
  const map = new Map<Ventana, Preparativo[]>(orden.map((v) => [v, []]))
  for (const p of ps) {
    if (p.estado === "descartado") continue
    const v = ventana(p, ahora)
    if (v === "pasado") continue
    map.get(v)!.push(p)
  }
  return orden
    .map((v) => ({ ventana: v, items: map.get(v)!.sort((a, b) => (a.avisarEn < b.avisarEn ? -1 : 1)) }))
    .filter((g) => g.items.length > 0)
}

/** Resumen para el chip de un evento: «3 preparativos, 1 listo». */
export function resumenEvento(ps: Preparativo[]): { total: number; listos: number } {
  const vivos = ps.filter((p) => p.estado !== "descartado")
  return { total: vivos.length, listos: vivos.filter((p) => p.estado === "listo").length }
}

const PREFIJO_TAREA = "tarea-"

/** La tarea detrás de un preparativo que vino del sistema (null si es local: una regla). */
export function tareaIdDePreparativo(id: string): number | null {
  if (!id.startsWith(PREFIJO_TAREA)) return null
  const n = Number(id.slice(PREFIJO_TAREA.length))
  return Number.isInteger(n) ? n : null
}

function esMomento(m: string | null): m is Momento {
  return m !== null && MOMENTOS.some((x) => x.key === m)
}

function origenDe(t: Tarea): Origen {
  if (t.origin === "extraction" || t.origin === "calendar") return "correo"
  if (t.origin === "investigado") return "investigado"
  return "manual"
}

/** Una tarea que es PARA un evento, vista como preparativo: cuándo avisa sale de su momento (o
 * el default) y del día y la hora del evento. null si la tarea no es para ningún evento con día. */
export function preparativoDeTarea(t: Tarea): Preparativo | null {
  const ev = t.evento
  if (!ev || !ev.dia) return null
  const momento = esMomento(t.momento) ? t.momento : MOMENTO_DEFAULT
  return {
    id: `${PREFIJO_TAREA}${t.id}`,
    texto: t.title,
    momento,
    avisarEn: avisarEn(momento, ev.dia, ev.hora),
    origen: origenDe(t),
    estado: t.status === "completada" ? "listo" : t.status === "cancelada" ? "descartado" : "pendiente",
    para: { tipo: "evento", id: ev.id, titulo: ev.titulo, dia: ev.dia, hora: ev.hora },
    fuenteInboxIds: t.sourceInboxIds.length ? t.sourceInboxIds : undefined,
    fuenteUrl: t.origin === "investigado" ? t.links[0] : undefined,
  }
}

/** Id estable de un preparativo: el mismo texto para la misma ocurrencia es el mismo preparativo. */
export function idPreparativo(tipo: string, id: number, dia: string, texto: string): string {
  const slug = texto
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 40)
  return `${tipo}-${id}-${dia}-${slug}`
}
