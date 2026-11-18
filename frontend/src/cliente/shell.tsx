// Marco del cliente de uso diario (`/app`). Pensado primero para el celular: pestañas abajo al
// alcance del pulgar, el botón «Anotar» y el micrófono siempre visibles (el micrófono le habla al
// asistente sobre lo que hay en pantalla) y una columna de lectura angosta. En
// pantallas anchas las pestañas suben a la barra de arriba. Mundo propio (`.cliente` en
// index.css: contorno grueso, sombra dura, campos planos), distinto de la consola técnica, que
// queda a un toque (la llave, arriba).
import "@fontsource-variable/archivo/wdth.css"
import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { NavLink, Outlet, useLocation } from "react-router-dom"
import {
  Bell,
  Bookmark,
  Boxes,
  CalendarDays,
  CircleCheck,
  Map as MapIcon,
  MessageCircle,
  Plus,
  RefreshCw,
  Sun,
  Wallet,
  WifiOff,
  Wrench,
} from "lucide-react"
import { ErrorBoundary } from "@/components/common/error-boundary"
import { ThemeToggle } from "@/components/shell/theme-toggle"
import { fetchNotifications } from "@/data/notifications"
import { describirCopia, reintentar, useConexion } from "@/lib/conexion"
import { cn } from "@/lib/utils"
import { useAsync } from "@/lib/use-async"
import { useAutoRefresh } from "@/state/auto-refresh"
import { Anotar } from "./anotar"
import { AlarmasEnSegundoPlano } from "./alarmas"
import { Microfono } from "./microfono"
import { contextoDeRuta, PantallaCtx } from "./pantalla"
import { RecargaCtx } from "./recarga"
import { RecibirCompartido } from "./recibir-compartido"
import { UMBRAL_PX, useTirarParaActualizar } from "./tirar"

const PESTANAS = [
  { to: "/app", label: "Hoy", icon: Sun, end: true },
  { to: "/app/agenda", label: "Agenda", icon: CalendarDays, end: false },
  { to: "/app/pendientes", label: "Pendientes", icon: CircleCheck, end: false },
  { to: "/app/plata", label: "Plata", icon: Wallet, end: false },
  { to: "/app/avisos", label: "Avisos", icon: Bell, end: false },
] as const

function Insignia({ n }: { n: number }) {
  if (n <= 0) return null
  return (
    <span className="c-cond absolute -top-2.5 -right-4 min-w-[20px] rounded-full border-2 border-c-borde bg-c-lila px-1 text-center text-[12px] leading-4 font-extrabold text-c-sobre">
      {n > 9 ? "9+" : n}
      <span className="sr-only"> sin leer</span>
    </span>
  )
}

function irAConsola() {
  try {
    sessionStorage.setItem("memex:consola", "1")
  } catch {
    // sin almacenamiento: la raíz vuelve a la app; la consola sigue en el menú
  }
}

export function ClienteShell({ children }: { children?: ReactNode }) {
  const [version, setVersion] = useState(0)
  const [anotando, setAnotando] = useState(false)
  const recargar = useCallback(() => setVersion((v) => v + 1), [])
  // Actualizar = todo lo que se ve vuelve a pedirse: lo que depende de `version` y cada `useAsync`
  // (el tick global). Lo dispara tirar hacia abajo, el botón de arriba y volver a la app.
  const { refreshNow, clock } = useAutoRefresh()
  const [girando, setGirando] = useState(false)
  const actualizar = useCallback(() => {
    refreshNow()
    recargar()
    setGirando(true)
    window.setTimeout(() => setGirando(false), 700)
  }, [refreshNow, recargar])
  const tiro = useTirarParaActualizar(actualizar)
  // Sin conexión con el servidor, lo que se ve es la copia guardada en el dispositivo (la última
  // vez que sí alcanzó). Cuando el servidor vuelve a contestar, todo se vuelve a pedir solo.
  const conexion = useConexion()
  const estabaSinConexion = useRef(false)
  useEffect(() => {
    if (estabaSinConexion.current && !conexion.sinConexion) actualizar()
    estabaSinConexion.current = conexion.sinConexion
  }, [conexion.sinConexion, actualizar])
  const reintentarConexion = useCallback(() => {
    reintentar()
    actualizar()
  }, [actualizar])
  // El dispositivo recuperó la red (salió del modo avión, agarró wifi): se prueba el servidor ya.
  useEffect(() => {
    window.addEventListener("online", reintentarConexion)
    return () => window.removeEventListener("online", reintentarConexion)
  }, [reintentarConexion])
  // Al volver a la app (estaba en segundo plano o en otra pestaña) lo que se ve puede ser viejo.
  const oculta = useRef<number | null>(null)
  useEffect(() => {
    const cambio = () => {
      if (document.hidden) oculta.current = Date.now()
      else if (oculta.current != null && Date.now() - oculta.current > 20_000) actualizar()
    }
    document.addEventListener("visibilitychange", cambio)
    return () => document.removeEventListener("visibilitychange", cambio)
  }, [actualizar])
  const anotar = useCallback(() => setAnotando(true), [])
  const ctx = useMemo(() => ({ version, recargar, anotar }), [version, recargar, anotar])
  const location = useLocation()
  const [contextoPagina, setContexto] = useState("")
  const pantalla = useMemo(() => ({ contexto: contextoPagina, setContexto }), [contextoPagina])
  const contexto = contextoPagina || contextoDeRuta(location.pathname)
  const avisos = useAsync(fetchNotifications, [version, location.pathname])
  // Lo del sistema cuenta solo si es grave (una fuente caída, una cuenta sin credenciales).
  const sinLeer = (avisos.data?.items ?? []).filter(
    (n) => !n.readAt && (n.audience === "personal" || n.severity === "critica" || n.severity === "alta"),
  ).length

  return (
    <RecargaCtx.Provider value={ctx}>
      <PantallaCtx.Provider value={pantalla}>
        <div className="cliente flex min-h-svh flex-col antialiased">
          <header className="sticky top-0 z-30 border-b-[2.5px] border-c-borde bg-c-sup pt-[env(safe-area-inset-top)]">
            <div className="mx-auto flex h-14 w-full max-w-5xl items-center gap-2 px-5">
              <span className="c-cond rounded-[6px] border-[2.5px] border-c-borde bg-c-amarillo px-2 py-0.5 text-[18px] font-extrabold text-c-sobre">
                memex
              </span>
              <nav className="ml-5 hidden items-center gap-1.5 md:flex" aria-label="Secciones">
                {PESTANAS.map((p) => (
                  <NavLink
                    key={p.to}
                    to={p.to}
                    end={p.end}
                    className={({ isActive }) =>
                      cn(
                        "relative rounded-[6px] border-2 px-3 py-1 text-[15px] font-bold transition-colors",
                        isActive ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent hover:border-c-borde",
                      )
                    }
                  >
                    {p.label}
                    {p.label === "Avisos" ? <Insignia n={sinLeer} /> : null}
                  </NavLink>
                ))}
              </nav>
              <div className="ml-auto flex items-center gap-1 sm:gap-2">
                <NavLink
                  to="/app/chat"
                  className="c-boton hidden h-9 items-center gap-1.5 bg-c-sup px-3 text-[15px] font-extrabold md:inline-flex"
                >
                  <MessageCircle className="size-4" strokeWidth={2.5} />
                  Asistente
                </NavLink>
                <button
                  type="button"
                  onClick={() => setAnotando(true)}
                  className="c-boton mr-1 hidden h-9 items-center gap-1.5 bg-c-amarillo px-3 text-[15px] font-extrabold text-c-sobre md:inline-flex"
                >
                  <Plus className="size-4" strokeWidth={3} />
                  Anotar
                </button>
                <NavLink
                  to="/app/guardados"
                  title="Guardados"
                  aria-label="Guardados: lo que mandaste para revisar después"
                  className={({ isActive }) =>
                    cn(
                      "inline-flex size-9 items-center justify-center rounded-[6px] border-2",
                      isActive ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent hover:border-c-borde",
                    )
                  }
                >
                  <Bookmark className="size-4" />
                </NavLink>
                <NavLink
                  to="/app/inventario"
                  title="Colecciones"
                  aria-label="Colecciones: lo que llevas anotado y lo que toca comprar"
                  className={({ isActive }) =>
                    cn(
                      "inline-flex size-9 items-center justify-center rounded-[6px] border-2",
                      isActive ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent hover:border-c-borde",
                    )
                  }
                >
                  <Boxes className="size-4" />
                </NavLink>
                <NavLink
                  to="/app/mapa"
                  title="Mapa"
                  aria-label="Mapa: dónde estás y a dónde vas"
                  className={({ isActive }) =>
                    cn(
                      "inline-flex size-9 items-center justify-center rounded-[6px] border-2",
                      isActive ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent hover:border-c-borde",
                    )
                  }
                >
                  <MapIcon className="size-4" />
                </NavLink>
                <button
                  type="button"
                  onClick={actualizar}
                  title="Actualizar"
                  aria-label="Actualizar lo que se ve"
                  className="inline-flex size-9 items-center justify-center rounded-[6px] border-2 border-transparent hover:border-c-borde"
                >
                  <RefreshCw className={cn("size-4", girando && "animate-spin motion-reduce:animate-none")} />
                </button>
                <ThemeToggle />
                <NavLink
                  to="/"
                  onClick={irAConsola}
                  title="Consola técnica"
                  aria-label="Consola técnica"
                  className="inline-flex size-9 items-center justify-center rounded-[6px] border-2 border-transparent hover:border-c-borde"
                >
                  <Wrench className="size-4" />
                </NavLink>
              </div>
            </div>
          </header>

          {conexion.sinConexion ? (
            <div role="status" className="sticky top-[calc(env(safe-area-inset-top)+56px)] z-30 border-b-[2.5px] border-c-borde bg-c-tinta text-c-sup">
              <div className="mx-auto flex w-full max-w-5xl items-center gap-2.5 px-5 py-2 text-[14px] font-bold">
                <WifiOff className="size-4 shrink-0" strokeWidth={2.5} aria-hidden />
                <span className="min-w-0">
                  Sin conexión con tu PC.
                  {conexion.copiaDe != null ? ` Ves lo ${describirCopia(conexion.copiaDe, clock.getTime())}.` : ""}
                </span>
                <button
                  type="button"
                  onClick={reintentarConexion}
                  className="ml-auto shrink-0 rounded-[6px] border-2 border-c-sup px-2 py-0.5 font-extrabold hover:bg-c-sup hover:text-c-tinta"
                >
                  Reintentar
                </button>
              </div>
            </div>
          ) : null}

          {tiro > 0 ? (
            <div
              aria-hidden
              className="pointer-events-none fixed inset-x-0 z-20 flex justify-center"
              style={{ top: `calc(env(safe-area-inset-top) + 56px + ${tiro - 40}px)` }}
            >
              <span className="c-caja inline-flex items-center gap-2 bg-c-sup px-3 py-1.5 text-[14px] font-extrabold">
                <RefreshCw className="size-4" style={{ transform: `rotate(${tiro * 4}deg)` }} />
                {tiro >= UMBRAL_PX ? "Suelta para actualizar" : "Tira para actualizar"}
              </span>
            </div>
          ) : null}
          <main className="flex-1 pb-[calc(10rem+env(safe-area-inset-bottom))] md:pb-24">
            <div className="mx-auto w-full max-w-5xl px-5 pt-6">
              <ErrorBoundary key={location.pathname}>{children ?? <Outlet />}</ErrorBoundary>
            </div>
          </main>

          <nav
            aria-label="Secciones"
            className="fixed inset-x-0 bottom-0 z-30 border-t-[2.5px] border-c-borde bg-c-sup pb-[env(safe-area-inset-bottom)] md:hidden"
          >
            <div className="mx-auto grid h-[68px] max-w-lg grid-cols-[1fr_1fr_auto_1fr_1fr_1fr] gap-1 px-1.5 py-1.5">
              {PESTANAS.map((p, i) => (
                <Fragment key={p.to}>
                  {i === 2 ? (
                    <NavLink
                      to="/app/chat"
                      aria-label="Asistente: escribir o mandar un audio"
                      className={({ isActive }) =>
                        cn(
                          "c-boton m-auto flex size-12 items-center justify-center text-c-sobre",
                          isActive ? "bg-c-tinta text-c-sup" : "bg-c-amarillo",
                        )
                      }
                    >
                      <MessageCircle className="size-6" strokeWidth={2.5} />
                    </NavLink>
                  ) : null}
                  <NavLink
                    to={p.to}
                    end={p.end}
                    className={({ isActive }) =>
                      cn(
                        "c-cond flex min-w-0 flex-col items-center justify-center gap-0.5 rounded-[6px] border-2 text-[13px] font-bold",
                        isActive ? "border-c-borde bg-c-tinta text-c-sup" : "border-transparent text-c-tenue",
                      )
                    }
                  >
                    <span className="relative">
                      <p.icon className="size-[22px]" strokeWidth={2.2} />
                      {p.label === "Avisos" ? <Insignia n={sinLeer} /> : null}
                    </span>
                    {p.label}
                  </NavLink>
                </Fragment>
              ))}
            </div>
          </nav>

          <Anotar abierto={anotando} onCerrar={() => setAnotando(false)} onCreado={recargar} />
          <Microfono contexto={contexto} onCambio={recargar} />
          <AlarmasEnSegundoPlano />
          <RecibirCompartido version={version} onCambio={recargar} />
        </div>
      </PantallaCtx.Provider>
    </RecargaCtx.Provider>
  )
}
