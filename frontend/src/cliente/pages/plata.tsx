// «Plata»: cuánto salió este mes y en qué, lo que quedó por resolver (cobros fallidos o pendientes)
// y los últimos movimientos. Mismo cálculo que la consola (`lib/finance-period`: solo lo que se
// movió cuenta y un reembolso descuenta), así los números coinciden en las dos.
import { useMemo, useState } from "react"
import { ChevronLeft, ChevronRight } from "lucide-react"
import { fetchFinanceTransactions, fetchPendingPayments } from "@/data/finance"
import { byCategory, shiftMonth, summarize } from "@/lib/finance-period"
import { money } from "@/lib/money"
import { useAsync } from "@/lib/use-async"
import { hoyIso, nombreMes } from "../dias"
import { useRecarga } from "../recarga"
import { Cargando, ErrorCarga, FilaMovimiento, FilaPago, Lista, Seccion, Vacio } from "../ui"

/** Transferencias entre cuentas propias y traspasos no son «gasto» del día a día. */
const NO_ES_GASTO = new Set(["transferencia", "traspaso"])

function marcador(set: (f: (prev: Set<number>) => Set<number>) => void) {
  return (id: number, fuera: boolean) =>
    set((prev) => {
      const next = new Set(prev)
      if (fuera) next.add(id)
      else next.delete(id)
      return next
    })
}

export function PlataPage() {
  const hoy = hoyIso()
  const mesActual = hoy.slice(0, 7)
  const { version } = useRecarga()
  const [mes, setMes] = useState(mesActual)
  const [resueltos, setResueltos] = useState<Set<number>>(new Set())
  const movs = useAsync(
    () =>
      fetchFinanceTransactions({
        since: `${mes}-01`,
        until: `${shiftMonth(mes, 1)}-01`,
        max: 2000,
      }),
    [mes, version],
  )
  const pagos = useAsync(() => fetchPendingPayments(30), [version])

  const monedas = useMemo(() => {
    const m = new Map<string, number>()
    for (const t of movs.data ?? []) m.set(t.currency, (m.get(t.currency) ?? 0) + 1)
    return [...m.entries()].sort((a, b) => b[1] - a[1]).map(([c]) => c)
  }, [movs.data])
  const moneda = monedas[0] ?? "COP"
  const filas = useMemo(() => (movs.data ?? []).filter((t) => t.currency === moneda), [movs.data, moneda])
  const delDia = useMemo(() => filas.filter((t) => !NO_ES_GASTO.has(t.category)), [filas])
  const resumen = useMemo(() => summarize(delDia), [delDia])
  const cats = useMemo(() => byCategory(delDia).slice(0, 6), [delDia])
  const max = cats[0]?.total ?? 0
  const ultimos = useMemo(
    () =>
      [...filas]
        .filter((t) => t.status === "completada")
        .sort((a, b) => (a.occurredOn < b.occurredOn ? 1 : a.occurredOn > b.occurredOn ? -1 : b.id - a.id))
        .slice(0, 12),
    [filas],
  )
  const otras = monedas.slice(1)
  const pagosVivos = (pagos.data ?? []).filter((p) => !resueltos.has(p.id))

  return (
    <div className="mx-auto max-w-2xl space-y-7">
      <header className="flex items-center justify-between gap-2">
        <button
          type="button"
          aria-label="Mes anterior"
          onClick={() => setMes((m) => shiftMonth(m, -1))}
          className="c-boton inline-flex size-11 items-center justify-center bg-c-sup"
        >
          <ChevronLeft className="size-5" />
        </button>
        <div className="text-center">
          <h1 className="text-[30px] leading-none font-black tracking-tight first-letter:uppercase">
            {nombreMes(mes).split(" de ")[0]}
          </h1>
          <p className="mt-1 text-[14px] font-semibold text-c-tenue">
            {mes === mesActual ? `Este mes, ${mes.slice(0, 4)}` : mes.slice(0, 4)}
          </p>
        </div>
        <button
          type="button"
          aria-label="Mes siguiente"
          disabled={mes >= mesActual}
          onClick={() => setMes((m) => shiftMonth(m, 1))}
          className="c-boton inline-flex size-11 items-center justify-center bg-c-sup disabled:opacity-30"
        >
          <ChevronRight className="size-5" />
        </button>
      </header>

      {movs.error ? (
        <ErrorCarga mensaje={movs.error} reintentar={movs.reload} />
      ) : !movs.data ? (
        <Cargando filas={3} />
      ) : (
        <>
          <div className="c-caja grid grid-cols-2 divide-x-2 divide-c-borde overflow-hidden bg-c-sup">
            <p className="px-4 py-3 text-[15px] font-bold">
              Salieron
              <span className="c-cond block text-[28px] leading-tight font-black">
                {money(resumen.expense, moneda)}
              </span>
            </p>
            <p className="px-4 py-3 text-[15px] font-bold">
              Entraron
              <span className="c-cond block text-[28px] leading-tight font-black">{money(resumen.income, moneda)}</span>
            </p>
          </div>
          {otras.length > 0 ? (
            <p className="-mt-3 text-[14px] font-medium text-c-tenue">
              También hubo movimientos en {otras.join(", ")}; están en la consola de finanzas.
            </p>
          ) : null}

          <Seccion titulo="En qué se fue">
            {cats.length === 0 ? (
              <Vacio>Sin gastos registrados en {nombreMes(mes).split(" de ")[0]}.</Vacio>
            ) : (
              <div className="c-caja space-y-4 bg-c-sup px-4 py-4">
                {cats.map((c) => (
                  <div key={c.category} className="space-y-1.5">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="text-[15px] font-bold">{c.label}</span>
                      <span className="c-cond text-[18px] font-extrabold">{money(c.total, moneda)}</span>
                    </div>
                    <div className="h-4 overflow-hidden rounded-[4px] border-2 border-c-borde bg-c-suave">
                      <div
                        className="h-full border-r-2 border-c-borde bg-c-azul"
                        style={{
                          width: `${max > 0 ? Math.max(3, (c.total / max) * 100) : 0}%`,
                        }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Seccion>
        </>
      )}

      {pagosVivos.length > 0 ? (
        <Seccion titulo="Por resolver" cuenta={pagosVivos.length}>
          <Lista>
            {pagosVivos.map((p) => (
              <FilaPago key={p.id} p={p} onResuelto={marcador(setResueltos)} />
            ))}
          </Lista>
        </Seccion>
      ) : null}

      {movs.data && ultimos.length > 0 ? (
        <Seccion titulo="Últimos movimientos">
          <Lista>
            {ultimos.map((t) => (
              <FilaMovimiento key={t.id} t={t} />
            ))}
          </Lista>
        </Seccion>
      ) : null}
    </div>
  )
}
