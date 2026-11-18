// Lógica pura del cliente de uso diario (sin React): el «hoy» en la zona del dueño, cómo se dice
// una fecha en palabras, qué eventos caen en un día y cómo se agrupan las tareas. Se prueba sola
// (`dias.test.ts`).
import type { Tarea } from "@/data/tareas"
import { tzOffsetMinutes } from "@/lib/timezone"
import type { ConsolidatedEvent } from "@/types/domain"

/** La zona en la que memex GUARDA fechas y horas (la casa del dueño). Lo que llega de la API está
 * en esta zona, pase lo que pase con el dispositivo. */
export const ZONA_CASA = "America/Bogota"

/** La zona donde está el dueño AHORA: la del dispositivo. El celular la cambia solo al viajar, y
 * la app muestra todo en ella («hora local» = la del lugar donde estoy, no la de casa). */
export function zonaActual(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || ZONA_CASA
  } catch {
    return ZONA_CASA
  }
}

/** ¿El dueño está fuera de casa (la zona del dispositivo no es la de casa)? */
export function enOtraZona(tz: string = zonaActual()): boolean {
  return tz !== ZONA_CASA
}

/** Una fecha y hora de pared (`YYYY-MM-DD`, `HH:MM[:SS]`) en la zona `desde`, dicha en la zona
 * `hasta`. Solo `Intl`, sin librería de zonas. */
export function wallclockEnZona(
  dia: string,
  hora: string,
  desde: string,
  hasta: string,
): { dia: string; hora: string } {
  const [y, m, d] = dia.split("-").map(Number)
  const [hh, mi] = hora.split(":").map(Number)
  const pared = Date.UTC(y, m - 1, d, hh, mi, 0)
  // El instante real: la hora de pared menos el offset de `desde`. Dos vueltas por si el offset
  // cambia justo ahí (salto de horario de verano).
  let instante = pared - tzOffsetMinutes(new Date(pared), desde) * 60_000
  instante = pared - tzOffsetMinutes(new Date(instante), desde) * 60_000
  const partes = new Intl.DateTimeFormat("en-CA", {
    timeZone: hasta,
    hour12: false,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).formatToParts(new Date(instante))
  const f: Record<string, string> = {}
  for (const p of partes) f[p.type] = p.value
  const h = f.hour === "24" ? "00" : f.hour
  return { dia: `${f.year}-${f.month}-${f.day}`, hora: `${h}:${f.minute}` }
}

/** Los eventos (guardados en hora de casa) dichos en la zona `tz`: fecha y hora de inicio y de fin
 * se mueven juntas, así un evento de las 20:00 en Bogotá es «mañana a la 01:00» en Lisboa. Los de
 * todo el día no cambian de día. En casa, se devuelven tal cual. */
export function enZona(events: ConsolidatedEvent[], tz: string = zonaActual()): ConsolidatedEvent[] {
  if (tz === ZONA_CASA) return events
  return events.map((e) => {
    if (!e.startTime) return e
    const ini = wallclockEnZona(e.startsOn, e.startTime, ZONA_CASA, tz)
    const upd: Partial<ConsolidatedEvent> = { startsOn: ini.dia, startTime: ini.hora }
    if (e.occursOn) upd.occursOn = ini.dia
    if (e.endTime) {
      const fin = wallclockEnZona(e.endsOn ?? e.startsOn, e.endTime, ZONA_CASA, tz)
      upd.endTime = fin.hora
      upd.endsOn = fin.dia !== ini.dia ? fin.dia : null
    }
    return { ...e, ...upd }
  })
}

const DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"]
const MESES = [
  "enero",
  "febrero",
  "marzo",
  "abril",
  "mayo",
  "junio",
  "julio",
  "agosto",
  "septiembre",
  "octubre",
  "noviembre",
  "diciembre",
]

/** Hoy (`YYYY-MM-DD`) en la zona donde está el dueño (la del dispositivo). */
export function hoyIso(now: Date = new Date(), tz: string = zonaActual()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(
    now,
  )
}

export function sumarDias(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number)
  return new Date(Date.UTC(y, m - 1, d) + n * 86_400_000).toISOString().slice(0, 10)
}

function utc(iso: string): number {
  const [y, m, d] = iso.split("-").map(Number)
  return Date.UTC(y, m - 1, d)
}

/** Días entre dos fechas `YYYY-MM-DD` (b − a). */
export function diasEntre(a: string, b: string): number {
  return Math.round((utc(b) - utc(a)) / 86_400_000)
}

function partes(iso: string): { dow: number; d: number; m: number; y: number } {
  const [y, m, d] = iso.split("-").map(Number)
  return { dow: new Date(Date.UTC(y, m - 1, d)).getUTCDay(), d, m, y }
}

/** «lunes 19 de octubre» (con año solo si no es el actual). */
export function fechaLarga(iso: string, hoy: string): string {
  const p = partes(iso)
  const anio = p.y !== partes(hoy).y ? ` de ${p.y}` : ""
  return `${DIAS[p.dow]} ${p.d} de ${MESES[p.m - 1]}${anio}`
}

/** «19 oct» */
export function fechaCorta(iso: string): string {
  const p = partes(iso)
  return `${p.d} ${MESES[p.m - 1].slice(0, 3)}`
}

/** «dom 26»: el día de la semana corto y el número, para el fin de algo que dura varios días. */
export function diaCorto(iso: string): string {
  const p = partes(iso)
  return `${DIAS[p.dow].slice(0, 3)} ${p.d}`
}

/** «octubre de 2026» para un `YYYY-MM`. */
export function nombreMes(key: string): string {
  const [y, m] = key.split("-").map(Number)
  return `${MESES[m - 1]} de ${y}`
}

function mayuscula(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1)
}

/** «Hoy», «Mañana», «Ayer» o «Jueves 22 de octubre». */
export function nombreDia(iso: string, hoy: string): string {
  const n = diasEntre(hoy, iso)
  if (n === 0) return "Hoy"
  if (n === 1) return "Mañana"
  if (n === -1) return "Ayer"
  return mayuscula(fechaLarga(iso, hoy))
}

export type TonoPlazo = "vencida" | "hoy" | "pronto" | "luego"

/** Cuánto falta o cuánto pasó de un plazo, en palabras: «venció hace 3 días», «hoy». */
export function plazo(iso: string, hoy: string): { texto: string; tono: TonoPlazo } {
  const n = diasEntre(hoy, iso)
  if (n < 0) return { texto: n === -1 ? "venció ayer" : `venció hace ${-n} días`, tono: "vencida" }
  if (n === 0) return { texto: "hoy", tono: "hoy" }
  if (n === 1) return { texto: "mañana", tono: "pronto" }
  if (n < 7) return { texto: `${DIAS[partes(iso).dow]} (en ${n} días)`, tono: "pronto" }
  return { texto: fechaCorta(iso), tono: "luego" }
}

/** «15:10» o «15:10–17:00»; null si es de todo el día. */
export function horario(e: Pick<ConsolidatedEvent, "startTime" | "endTime">): string | null {
  if (!e.startTime) return null
  const ini = e.startTime.slice(0, 5)
  return e.endTime ? `${ini}–${e.endTime.slice(0, 5)}` : ini
}

/** Un evento largo (convocatoria de semanas) no es «agenda del día»: más de esto va solo el día que
 * empieza. */
export const MAX_DIAS_EN_AGENDA = 4

export function esMio(e: Pick<ConsolidatedEvent, "commitment">): boolean {
  return e.commitment === "confirmado" || e.commitment === "provisional"
}

/** Una convocatoria presencial fuera de tu zona: no es tuya y no podrías ir sin viajar. Lo tuyo
 * nunca es «lejana», quede donde quede. */
export function esLejana(e: Pick<ConsolidatedEvent, "commitment" | "fueraDeZona">): boolean {
  return !esMio(e) && e.fueraDeZona === true
}

/** Eventos que ocupan `dia`. Por default solo los tuyos (confirmados y provisionales); con
 * `conAnuncios` también las convocatorias virtuales o de tu zona, y con `conLejanas` además las
 * presenciales de otras partes. Los que duran más de `MAX_DIAS_EN_AGENDA` días solo aparecen el día
 * que empiezan. Orden: todo el día primero, después por hora. */
export function eventosDelDia(
  events: ConsolidatedEvent[],
  dia: string,
  conAnuncios = false,
  conLejanas = false,
): ConsolidatedEvent[] {
  const out = events.filter((e) => {
    if (!conAnuncios && !esMio(e)) return false
    if (!conLejanas && esLejana(e)) return false
    const fin = e.endsOn && e.endsOn > e.startsOn ? e.endsOn : e.startsOn
    if (dia < e.startsOn || dia > fin) return false
    const largo = diasEntre(e.startsOn, fin) + 1 > MAX_DIAS_EN_AGENDA
    return !largo || dia === e.startsOn
  })
  return out.sort((a, b) => {
    const ta = a.startTime ?? ""
    const tb = b.startTime ?? ""
    if (ta === tb) return a.title.localeCompare(b.title)
    return ta < tb ? -1 : 1
  })
}

export type Grupo = "vencidas" | "hoy" | "semana" | "luego" | "sin_fecha"

export const GRUPO_TITULO: Record<Grupo, string> = {
  vencidas: "Atrasadas",
  hoy: "Para hoy",
  semana: "Esta semana",
  luego: "Más adelante",
  sin_fecha: "Sin fecha",
}

export function grupoDe(t: Pick<Tarea, "dueOn">, hoy: string): Grupo {
  if (!t.dueOn) return "sin_fecha"
  const n = diasEntre(hoy, t.dueOn)
  if (n < 0) return "vencidas"
  if (n === 0) return "hoy"
  if (n < 7) return "semana"
  return "luego"
}

const PRIO: Record<string, number> = { alta: 0, normal: 1, baja: 2 }

/** Tareas pendientes en grupos (en este orden), cada uno por fecha y después prioridad. Los
 * proyectos (tareas padre) no se listan: se listan sus pasos. */
export function agruparTareas(tareas: Tarea[], hoy: string): { grupo: Grupo; tareas: Tarea[] }[] {
  const orden: Grupo[] = ["vencidas", "hoy", "semana", "luego", "sin_fecha"]
  const map = new Map<Grupo, Tarea[]>(orden.map((g) => [g, []]))
  for (const t of tareas) {
    if (t.isParent || t.status === "completada" || t.status === "cancelada") continue
    map.get(grupoDe(t, hoy))!.push(t)
  }
  return orden
    .map((g) => ({
      grupo: g,
      tareas: map.get(g)!.sort((a, b) => {
        const fa = a.dueOn ?? "9999"
        const fb = b.dueOn ?? "9999"
        if (fa !== fb) return fa < fb ? -1 : 1
        return (PRIO[a.priority] ?? 1) - (PRIO[b.priority] ?? 1)
      }),
    }))
    .filter((g) => g.tareas.length > 0)
}

/** Los enlaces de los avisos apuntan a la consola técnica; los que tienen equivalente en la app
 * se quedan en la app. */
export function enlaceEnApp(deepLink: string | null): string | null {
  if (!deepLink) return null
  const path = deepLink.split("?")[0]
  if (path.startsWith("/finanzas")) return "/app/plata"
  if (path.startsWith("/tareas")) return "/app/pendientes"
  if (path.startsWith("/calendario")) return "/app/agenda"
  if (path.startsWith("/notificaciones")) return "/app/avisos"
  const asunto = /^\/asuntos\/(\d+)/.exec(path)
  if (asunto) return `/app/asuntos/${asunto[1]}`
  if (path === "/asuntos") return "/app/pendientes?vista=asuntos"
  return deepLink
}

/** Saludo según la hora donde está el dueño. */
export function saludo(now: Date = new Date(), tz: string = zonaActual()): string {
  const h = Number(new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", hour12: false }).format(now))
  if (h < 5) return "Buenas noches"
  if (h < 12) return "Buenos días"
  if (h < 19) return "Buenas tardes"
  return "Buenas noches"
}

/** Cómo se llama la ciudad de una zona IANA, en español: «Europe/Lisbon» → «Lisboa». */
const CIUDADES: Record<string, string> = {
  Lisbon: "Lisboa",
  London: "Londres",
  New_York: "Nueva York",
  Mexico_City: "Ciudad de México",
  Sao_Paulo: "São Paulo",
  Buenos_Aires: "Buenos Aires",
  Paris: "París",
  Rome: "Roma",
  Berlin: "Berlín",
  Brussels: "Bruselas",
  Amsterdam: "Ámsterdam",
  Zurich: "Zúrich",
  Atlantic: "Atlántico",
  Canary: "Canarias",
}

export function ciudadDeZona(tz: string | undefined): string {
  if (!tz) return ""
  if (/^[+-]\d{2}:\d{2}$|^UTC$/.test(tz)) return tz === "UTC" ? "UTC" : `UTC${tz}`
  const ultimo = tz.split("/").pop() ?? tz
  return CIUDADES[ultimo] ?? ultimo.replace(/_/g, " ")
}
