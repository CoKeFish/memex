import type { LucideIcon } from "lucide-react"
import {
  Activity,
  Bell,
  BookOpen,
  Database,
  DollarSign,
  Image,
  LayoutDashboard,
  MapPinned,
  Network,
  CalendarDays,
  ClipboardCheck,
  Filter,
  Gauge,
  HeartPulse,
  ListChecks,
  PlusCircle,
  Radar,
  ScrollText,
  ShieldCheck,
  Share2,
  MessageSquareText,
  SlidersHorizontal,
  Smartphone,
  Sun,
  Contact,
  Trophy,
  UserCog,
  Wallet,
} from "lucide-react"

export interface NavItem {
  path: string
  label: string
  icon: LucideIcon
  /** Vista stub (categoría del catálogo aún no maquetada en esta sesión). */
  stub?: boolean
  /** Muestra el contador de "pendiente de revisión". */
  reviewBadge?: boolean
}

export interface NavGroup {
  /** Clave estable para persistir el estado de colapso. */
  id: string
  /** Encabezado del grupo. Ausente = grupo sin header (inicio / cuenta). */
  label?: string
  /** Solo los grupos con header pueden plegarse. */
  collapsible?: boolean
  items: NavItem[]
}

/**
 * Menú lateral agrupado por flujo de datos: entra (ingesta) → se procesa →
 * vive en los dominios → se observa. Inicio y Cuenta quedan sin header.
 */
export const NAV_GROUPS: NavGroup[] = [
  {
    id: "inicio",
    items: [
      { path: "/app", label: "App de uso diario", icon: Sun },
      { path: "/", label: "Resumen", icon: LayoutDashboard },
      { path: "/revision", label: "Revisión", icon: ListChecks, reviewBadge: true },
      { path: "/notificaciones", label: "Notificaciones", icon: Bell },
    ],
  },
  {
    id: "ingesta",
    label: "Ingesta",
    collapsible: true,
    items: [
      { path: "/carga", label: "Carga / ingesta", icon: PlusCircle },
      { path: "/filtros", label: "Filtros", icon: Filter },
      { path: "/ocr", label: "Multimedia / OCR", icon: Image },
      { path: "/datos", label: "Datos", icon: Database },
    ],
  },
  {
    id: "proceso",
    label: "Proceso",
    collapsible: true,
    items: [
      { path: "/pipeline", label: "Pipeline", icon: Activity },
      { path: "/procesamiento", label: "Procesamiento", icon: SlidersHorizontal },
      { path: "/prompts", label: "Prompts", icon: MessageSquareText },
    ],
  },
  {
    id: "dominios",
    label: "Dominios",
    collapsible: true,
    items: [
      { path: "/calendario", label: "Calendario", icon: CalendarDays },
      { path: "/preparativos", label: "Preparativos", icon: ClipboardCheck },
      { path: "/mapa", label: "Mapa", icon: MapPinned },
      { path: "/radar", label: "Radar", icon: Radar },
      { path: "/directorio", label: "Directorio", icon: Contact },
      { path: "/jerarquia", label: "Jerarquía", icon: Network },
      { path: "/finanzas", label: "Finanzas", icon: Wallet },
      { path: "/bienestar", label: "Bienestar", icon: HeartPulse },
      { path: "/hackathones", label: "Hackatones", icon: Trophy },
      { path: "/asuntos", label: "Asuntos", icon: BookOpen },
      { path: "/tareas", label: "Tareas", icon: ListChecks },
      { path: "/grafo", label: "Grafo", icon: Share2 },
    ],
  },
  {
    id: "observabilidad",
    label: "Observabilidad",
    collapsible: true,
    items: [
      { path: "/logs", label: "Logs", icon: ScrollText },
      { path: "/metricas", label: "Métricas y costo", icon: DollarSign },
      { path: "/relevancia", label: "Relevancia", icon: Gauge },
      { path: "/calidad", label: "Calidad y precisión", icon: ShieldCheck },
    ],
  },
  {
    id: "cuenta",
    items: [{ path: "/cuenta", label: "Cuenta", icon: UserCog }],
  },
]

/** Solo en la app del celular (ver `lib/native`): servidor y ubicación en segundo plano. */
export const CELULAR_GROUP: NavGroup = {
  id: "celular",
  items: [{ path: "/celular", label: "Celular", icon: Smartphone }],
}

export function navGroups(native: boolean): NavGroup[] {
  return native ? [...NAV_GROUPS, CELULAR_GROUP] : NAV_GROUPS
}

/** Lista plana derivada para consumidores sin grupos (paleta de comandos, títulos). */
export const NAV: NavItem[] = NAV_GROUPS.flatMap((g) => g.items)

const ALL_ITEMS: NavItem[] = [...NAV, ...CELULAR_GROUP.items]

export function navTitle(pathname: string): string {
  const exact = ALL_ITEMS.find((n) => n.path === pathname)
  if (exact) return exact.label
  const prefix = ALL_ITEMS.filter((n) => n.path !== "/").find((n) => pathname.startsWith(n.path))
  return prefix?.label ?? "Resumen"
}
