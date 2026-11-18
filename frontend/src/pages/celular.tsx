// «Celular»: lo que solo existe en la app Android. (1) A qué servidor hablar —en el celular el panel
// no tiene «mismo origen»; la dirección (p. ej. la de Tailscale) se guarda en el dispositivo, nunca
// en el código—. (2) La ubicación en segundo plano: prender/apagar, estado y permisos. Vive fuera
// del shell porque es la primera pantalla cuando todavía no hay servidor.
import { ArrowRight, LocateFixed, Server, Settings2 } from "lucide-react"
import { type FormEvent, type ReactNode, useState } from "react"
import { useNavigate } from "react-router-dom"
import { ApiError, apiGet } from "@/lib/api"
import { isNative } from "@/lib/native"
import { currentServer, normalizeServerUrl, saveServer } from "@/lib/server"
import type { Cadence, Motion } from "@/mobile/pings"
import { flushNow, openAppSettings, setCadence, startTracking, stopTracking, useTracking } from "@/mobile/tracking"
import { useSession } from "@/state/session"

type Probe = { state: "idle" | "busy" | "ok" | "error"; detail: string }

function hhmm(iso: string | null): string {
  if (!iso) return "—"
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleTimeString("es-CO", { hour: "2-digit", minute: "2-digit" })
}

const MOTION_LABEL: Record<Motion, string> = {
  inicio: "primer punto",
  movimiento: "en movimiento",
  quieto: "quieto",
}

const CAMPO =
  "h-11 w-full rounded-md border-[2.5px] border-c-borde bg-c-sup px-3 text-[16px] font-semibold text-c-tinta placeholder:font-medium placeholder:text-c-tenue"
const NUMERO =
  "c-cond h-10 w-20 rounded-md border-[2.5px] border-c-borde bg-c-sup text-center text-[17px] font-extrabold text-c-tinta"
const BOTON = "c-boton inline-flex h-11 items-center justify-center gap-2 px-4 text-[15px] font-extrabold"

/** Una sección de la pantalla: la caja del mundo con su título. */
function Seccion({
  icono,
  titulo,
  sub,
  children,
}: {
  icono: ReactNode
  titulo: string
  sub?: string
  children: ReactNode
}) {
  return (
    <section className="c-caja space-y-4 bg-c-sup px-4 py-4">
      <header className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-md border-[2.5px] border-c-borde bg-c-amarillo text-c-sobre">
          {icono}
        </span>
        <div className="min-w-0">
          <h2 className="text-[20px] leading-tight font-black tracking-tight">{titulo}</h2>
          {sub ? <p className="mt-1 text-[14px] leading-snug font-semibold text-c-tenue">{sub}</p> : null}
        </div>
      </header>
      {children}
    </section>
  )
}

function CadenceForm({ cadence }: { cadence: Cadence }) {
  const [stillMin, setStillMin] = useState(String(Math.round(cadence.stillIntervalS / 60)))
  const [movingS, setMovingS] = useState(String(cadence.movingIntervalS))
  const [movingM, setMovingM] = useState(String(cadence.movingDistanceM))
  const [saved, setSaved] = useState<string | null>(null)

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    const next = setCadence({
      stillIntervalS: Number(stillMin) * 60,
      movingIntervalS: Number(movingS),
      movingDistanceM: Number(movingM),
    })
    setStillMin(String(Math.round(next.stillIntervalS / 60)))
    setMovingS(String(next.movingIntervalS))
    setMovingM(String(next.movingDistanceM))
    setSaved(
      `Guardado: quieto, cada ${Math.round(next.stillIntervalS / 60)} min; en movimiento, cada ${next.movingIntervalS} s si avanzaste ${next.movingDistanceM} m.`,
    )
  }

  return (
    <form onSubmit={onSubmit} className="space-y-3 rounded-md border-[2.5px] border-c-borde bg-c-suave p-3.5">
      <p className="text-[15px] font-extrabold">Cada cuánto se registra</p>
      <div className="flex flex-wrap items-center gap-2 text-[15px] font-semibold">
        <span>Quieto: cada</span>
        <input
          className={NUMERO}
          type="number"
          inputMode="numeric"
          min={1}
          max={1440}
          value={stillMin}
          onChange={(e) => setStillMin(e.target.value)}
          aria-label="Minutos estando quieto"
        />
        <span>min</span>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[15px] font-semibold">
        <span>En movimiento: cada</span>
        <input
          className={NUMERO}
          type="number"
          inputMode="numeric"
          min={5}
          max={600}
          value={movingS}
          onChange={(e) => setMovingS(e.target.value)}
          aria-label="Segundos en movimiento"
        />
        <span>s, si avanzaste</span>
        <input
          className={NUMERO}
          type="number"
          inputMode="numeric"
          min={10}
          max={1000}
          value={movingM}
          onChange={(e) => setMovingM(e.target.value)}
          aria-label="Metros avanzados"
        />
        <span>m</span>
      </div>
      <button type="submit" className={`${BOTON} bg-c-sup`}>
        Guardar
      </button>
      {saved ? <p className="text-[13px] font-semibold text-c-tenue">{saved}</p> : null}
    </form>
  )
}

function ServerPanel({ onConnected }: { onConnected: () => void }) {
  const initial = currentServer()
  const [url, setUrl] = useState(initial.url ?? "")
  const [token, setToken] = useState(initial.token ?? "")
  const [probe, setProbe] = useState<Probe>({ state: "idle", detail: "" })
  const { refresh } = useSession()

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    const norm = normalizeServerUrl(url)
    if (!norm) {
      setProbe({ state: "error", detail: "Escribe la dirección del servidor, p. ej. https://mi-pc.mi-red.ts.net" })
      return
    }
    saveServer({ url: norm, token: token.trim() || null })
    setUrl(norm)
    setProbe({ state: "busy", detail: "Probando la conexión…" })
    try {
      const v = await apiGet<{ code_version: string; schema_revision: string | null }>("/version")
      await refresh()
      setProbe({ state: "ok", detail: `Conectado. El servidor tiene la versión ${v.code_version}.` })
      onConnected()
    } catch (err) {
      setProbe({
        state: "error",
        detail:
          err instanceof ApiError
            ? `El servidor respondió ${err.status}: ${err.detail}`
            : "No se pudo llegar al servidor. ¿Tailscale está conectado en el celular y el PC encendido?",
      })
    }
  }

  return (
    <Seccion
      icono={<Server className="size-5" aria-hidden />}
      titulo="A qué PC se conecta"
      sub="La dirección de memex, la misma que abres en el navegador. Queda guardada solo en este celular."
    >
      <form onSubmit={onSubmit} className="space-y-3.5">
        <label className="block space-y-1.5">
          <span className="text-[14px] font-extrabold">Dirección</span>
          <input
            className={CAMPO}
            type="url"
            inputMode="url"
            autoCapitalize="none"
            autoCorrect="off"
            placeholder="https://mi-pc.mi-red.ts.net"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
        </label>
        <label className="block space-y-1.5">
          <span className="text-[14px] font-extrabold">Token (solo si el servidor pide entrar)</span>
          <input
            className={CAMPO}
            type="password"
            autoComplete="off"
            placeholder="Vacío = sin token"
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
        </label>
        <button
          type="submit"
          disabled={probe.state === "busy"}
          className={`${BOTON} w-full bg-c-amarillo text-c-sobre`}
        >
          Guardar y probar
        </button>
        {probe.state !== "idle" ? (
          <p
            className={
              probe.state === "error"
                ? "text-[14px] font-bold text-c-coral"
                : probe.state === "ok"
                  ? "text-[14px] font-bold"
                  : "text-[14px] font-semibold text-c-tenue"
            }
          >
            {probe.detail}
          </p>
        ) : null}
      </form>
    </Seccion>
  )
}

function Dato({ etiqueta, valor }: { etiqueta: string; valor: string | number }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-t-2 border-c-borde py-2 first:border-t-0">
      <dt className="text-[14px] font-semibold text-c-tenue">{etiqueta}</dt>
      <dd className="c-cond text-right text-[16px] font-extrabold">{valor}</dd>
    </div>
  )
}

function LocationPanel({ hasServer }: { hasServer: boolean }) {
  const t = useTracking()
  const [busy, setBusy] = useState(false)

  async function toggle(on: boolean) {
    setBusy(true)
    try {
      if (on) await startTracking()
      else await stopTracking()
    } finally {
      setBusy(false)
    }
  }

  const fix = t.lastFix
  const acc = t.lastAccepted
  const stillMin = Math.round(t.cadence.stillIntervalS / 60)
  const registro = acc
    ? `${hhmm(acc.captured_at)}${t.lastMotion ? `, ${MOTION_LABEL[t.lastMotion]}` : ""} (±${Math.round(acc.accuracy_m ?? 0)} m)`
    : "—"
  return (
    <Seccion
      icono={<LocateFixed className="size-5" aria-hidden />}
      titulo="Mandar mi ubicación"
      sub={`Quieto, un punto cada ${stillMin} min; en movimiento, uno cada ${t.cadence.movingIntervalS} s si avanzaste ${t.cadence.movingDistanceM} m. También con la pantalla apagada: memex la usa para saber dónde estás y avisarte cuándo salir.`}
    >
      <div className="flex items-center justify-between gap-3 rounded-md border-[2.5px] border-c-borde bg-c-suave p-3.5">
        <div>
          <p className="text-[17px] font-extrabold">{t.active ? "Prendida" : "Apagada"}</p>
          <p className="text-[13px] font-semibold text-c-tenue">
            {!hasServer
              ? "Primero guarda el servidor."
              : t.active
                ? "Android muestra una notificación fija mientras esté prendida."
                : "Al prenderla, Android pide permiso de ubicación: elige «Permitir todo el tiempo»."}
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={t.active}
          aria-label="Mandar mi ubicación"
          disabled={busy || !hasServer}
          onClick={() => void toggle(!t.active)}
          className={`c-boton relative h-9 w-16 shrink-0 disabled:opacity-50 ${t.active ? "bg-c-verde" : "bg-c-sup"}`}
        >
          <span
            className={`absolute top-1/2 size-6 -translate-y-1/2 rounded-[4px] border-[2.5px] border-c-borde bg-c-sup transition-[left] ${t.active ? "left-[calc(100%-1.75rem)]" : "left-1"}`}
          />
        </button>
      </div>

      <dl>
        <Dato etiqueta="Último registro" valor={registro} />
        <Dato
          etiqueta="Última lectura del GPS"
          valor={fix ? `${hhmm(fix.captured_at)} (±${Math.round(fix.accuracy_m ?? 0)} m)` : "—"}
        />
        <Dato etiqueta="Último envío" valor={hhmm(t.lastSentAt)} />
        <Dato etiqueta="Enviados en esta sesión" valor={t.sentTotal} />
        <Dato etiqueta="Esperando señal" valor={t.pending} />
      </dl>

      {t.error ? <p className="text-[14px] font-bold text-c-coral">{t.error}</p> : null}

      <CadenceForm
        key={`${t.cadence.stillIntervalS}-${t.cadence.movingIntervalS}-${t.cadence.movingDistanceM}`}
        cadence={t.cadence}
      />

      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          className={`${BOTON} bg-c-sup disabled:opacity-50`}
          disabled={t.pending === 0 || !hasServer}
          onClick={() => void flushNow()}
        >
          Enviar ahora
        </button>
        <button type="button" className={`${BOTON} bg-c-sup`} onClick={() => void openAppSettings()}>
          <Settings2 className="size-4" aria-hidden /> Ajustes de la app
        </button>
      </div>
      <p className="text-[13px] font-semibold text-c-tenue">
        Para que no se corte, en Ajustes, Batería, deja a memex «sin restricciones». Si cierras la app del todo
        (deslizándola), la ubicación se detiene hasta que la vuelvas a abrir.
      </p>
    </Seccion>
  )
}

export function CelularPage() {
  const navigate = useNavigate()
  const native = isNative()
  const [hasServer, setHasServer] = useState(() => currentServer().url !== null)

  return (
    <div className="cliente min-h-svh px-4 pt-[max(1.25rem,env(safe-area-inset-top))] pb-10">
      <div className="mx-auto w-full max-w-xl space-y-6">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-[32px] leading-none font-black tracking-tight">Celular</h1>
            <p className="mt-1.5 text-[15px] font-semibold text-c-tenue">
              {native
                ? "La conexión con tu PC y la ubicación en segundo plano."
                : "Esta pantalla configura la app Android. En el navegador, memex ya habla con este servidor."}
            </p>
          </div>
          {hasServer || !native ? (
            <button type="button" className={`${BOTON} bg-c-amarillo text-c-sobre`} onClick={() => navigate("/")}>
              Ir a memex <ArrowRight className="size-4" aria-hidden />
            </button>
          ) : null}
        </header>

        {native ? (
          <>
            <ServerPanel onConnected={() => setHasServer(true)} />
            <LocationPanel hasServer={hasServer} />
          </>
        ) : (
          <section className="c-caja space-y-2 bg-c-sup px-4 py-4 text-[15px] font-semibold text-c-tenue">
            <p>
              La app Android se instala con el APK que genera <code>scripts/build_android.ps1</code>. Al abrirla pide la
              dirección de este servidor y, con la ubicación prendida, manda tus puntos a{" "}
              <code>/gateway/location/pings</code>.
            </p>
            <p>
              Cómo se construye y qué necesita el PC: <code>docs/movil.md</code>.
            </p>
          </section>
        )}
      </div>
    </div>
  )
}
