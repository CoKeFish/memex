// Lo que se repite: suscripciones y cobros con cadencia. Responde «¿cuánto tengo comprometido cada
// mes y qué se viene?». Salen de tres lados: lo que un recibo declara («plan mensual, se renueva
// el 1»), el ritmo de los cobros, o lo que cargás a mano. Acá también se administran: agregar una
// que memex no ve, corregirla, cancelarla o decir que no era una suscripción.

import { useState } from "react"
import { toast } from "sonner"
import { ChevronRight, MoreHorizontal, Plus } from "lucide-react"
import { cn } from "@/lib/utils"
import { money } from "@/lib/money"
import { Panel, PanelBody, PanelHeader } from "@/components/common/panel"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  createSubscription,
  patchSubscription,
  SUBSCRIPTION_PERIODS,
  type Subscription,
  type SubscriptionCommitment,
  type SubscriptionPeriod,
} from "@/data"

function cuando(days: number | null): string {
  if (days === null) return "sin fecha"
  if (days <= 0) return "hoy"
  if (days === 1) return "mañana"
  return `en ${days} d`
}

/** De dónde salió, en palabras: es lo que explica por qué está (o no) en la lista. */
const SOURCE_HINT: Record<string, string> = {
  declarada: "lo dice el recibo",
  manual: "la cargaste vos",
  inferida: "por el ritmo de los cobros",
}

function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

function todayIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
}

interface Draft {
  name: string
  amount: string
  currency: string
  period: SubscriptionPeriod
  nextRenewalOn: string
}

function draftOf(s: Subscription | null, currency: string): Draft {
  return {
    name: s?.name ?? "",
    amount: s?.amountTypical != null ? String(s.amountTypical) : "",
    currency: s?.currency ?? currency,
    period: s?.period || "monthly",
    nextRenewalOn: s?.nextRenewalOn ?? todayIso(),
  }
}

/** Alta o corrección. `editing = null` es una nueva. La moneda solo se elige al crear: cambiarla
 *  después sería otra suscripción. */
function SubscriptionDialog({
  open,
  editing,
  currency,
  onClose,
  onSaved,
}: {
  open: boolean
  editing: Subscription | null
  currency: string
  onClose: () => void
  onSaved: () => void
}) {
  const [draft, setDraft] = useState<Draft>(() => draftOf(editing, currency))
  const [busy, setBusy] = useState(false)
  const amount = Number(draft.amount.replace(",", "."))
  const valid =
    draft.name.trim().length > 0 &&
    Number.isFinite(amount) &&
    amount > 0 &&
    draft.currency.trim().length === 3 &&
    draft.nextRenewalOn.length === 10

  async function save(): Promise<void> {
    setBusy(true)
    try {
      const input = {
        name: draft.name.trim(),
        amount,
        currency: draft.currency.trim().toUpperCase(),
        period: draft.period,
        nextRenewalOn: draft.nextRenewalOn,
      }
      if (editing) await patchSubscription(editing.id, input)
      else await createSubscription(input)
      toast.success(editing ? `${input.name}: corregida` : `${input.name}: agregada`)
      onSaved()
      onClose()
    } catch (e) {
      toast.error(`Suscripción: ${errMsg(e)}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !o && !busy && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{editing ? "Corregir suscripción" : "Agregar suscripción"}</DialogTitle>
          <DialogDescription>
            {editing
              ? "Lo que cambies queda fijo: memex no lo vuelve a pisar, solo le suma los cobros que vea."
              : "Para algo que pagás y memex no ve: otro medio de pago, o todavía sin cobros."}
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor="sub-name">Nombre</Label>
            <Input
              id="sub-name"
              autoFocus
              value={draft.name}
              onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              placeholder="Cómo la conocés (la app, el plan)"
            />
          </div>
          <div className="grid grid-cols-[1fr_6rem] gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor="sub-amount">Monto de cada cobro</Label>
              <Input
                id="sub-amount"
                inputMode="decimal"
                value={draft.amount}
                onChange={(e) => setDraft({ ...draft, amount: e.target.value })}
                placeholder="59000"
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="sub-currency">Moneda</Label>
              <Input
                id="sub-currency"
                value={draft.currency}
                disabled={editing !== null}
                maxLength={3}
                onChange={(e) => setDraft({ ...draft, currency: e.target.value.toUpperCase() })}
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1.5">
              <Label>Se cobra</Label>
              <Select
                value={draft.period}
                onValueChange={(v) => setDraft({ ...draft, period: v as SubscriptionPeriod })}
              >
                <SelectTrigger className="w-full" aria-label="Cada cuánto se cobra">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {SUBSCRIPTION_PERIODS.map((p) => (
                    <SelectItem key={p.value} value={p.value}>
                      {p.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="sub-renewal">Próximo cobro</Label>
              <Input
                id="sub-renewal"
                type="date"
                value={draft.nextRenewalOn}
                onChange={(e) => setDraft({ ...draft, nextRenewalOn: e.target.value })}
              />
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="ghost" disabled={busy} onClick={onClose}>
            Cancelar
          </Button>
          <Button disabled={busy || !valid} onClick={() => void save()}>
            Guardar
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const MONTHS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

/** «jun 2026» a partir de `YYYY-MM-DD`. */
function mesDe(iso: string): string {
  const [y, m] = iso.split("-").map(Number)
  return `${MONTHS[m - 1]} ${y}`
}

/** Una suscripción. La que sigue viva dice cuándo se cobra; la que dejó de verse dice cuándo fue
 *  el último cobro, que es lo que sirve para decidir si la cancelaste o falta un extracto. */
function Row({
  s,
  onEdit,
  onStatus,
}: {
  s: Subscription
  onEdit: (s: Subscription) => void
  onStatus: (s: Subscription, status: "cancelada" | "descartada") => Promise<void>
}) {
  const dormida = s.status === "sin_cobros"
  const detalle = [
    s.name !== s.provider ? `cobra ${s.provider}` : null,
    s.cadenceHuman || "cadencia por confirmar",
  ].filter(Boolean)
  return (
    <li className="flex items-center gap-2 py-2 pl-4 pr-2 text-sm">
      <span className={cn("min-w-0 flex-1", dormida && "opacity-75")}>
        <span
          className="block truncate font-medium"
          title={SOURCE_HINT[s.source] ? `Está acá porque ${SOURCE_HINT[s.source]}` : undefined}
        >
          {s.name}
        </span>
        <span className="block truncate text-[11px] text-muted-foreground" title={detalle.join(" · ")}>
          {detalle.join(" · ")}
        </span>
      </span>
      <span className={cn("shrink-0 text-right", dormida && "opacity-75")}>
        <span className="num block text-sm">
          {s.amountTypical === null ? "—" : money(s.amountTypical, s.currency)}
          {s.amountVaries && (
            <span className="ml-1 text-[11px] text-muted-foreground" title="El monto cambia entre cobros">
              aprox.
            </span>
          )}
        </span>
        <span
          className="num block text-[11px] text-muted-foreground"
          title={
            dormida
              ? s.lastChargeOn
                ? `Último cobro visto: ${s.lastChargeOn}`
                : "Todavía no se vio ningún cobro"
              : s.nextRenewalOn
                ? `Próximo cobro: ${s.nextRenewalOn}`
                : undefined
          }
        >
          {dormida
            ? s.lastChargeOn
              ? `último: ${mesDe(s.lastChargeOn)}`
              : "sin cobros vistos"
            : cuando(s.daysUntil)}
        </span>
      </span>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-xs" aria-label={`Opciones de ${s.name}`}>
            <MoreHorizontal />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => onEdit(s)}>Corregir…</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void onStatus(s, "cancelada")}>
            La cancelé
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void onStatus(s, "descartada")}>
            No es una suscripción
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </li>
  )
}

export function RecurringPanel({
  items,
  commitment,
  currency,
  onChanged,
}: {
  items: Subscription[]
  commitment: SubscriptionCommitment[]
  /** Moneda de la vista: la que propone el formulario al agregar. */
  currency: string
  /** Tras agregar, corregir o cancelar: recargar la lista. */
  onChanged: () => void
}) {
  // `key` distinto por apertura: el formulario arranca limpio con los datos de esa fila.
  const [dialog, setDialog] = useState<{ editing: Subscription | null; key: number } | null>(null)
  const edit = (s: Subscription): void => setDialog({ editing: s, key: Date.now() })
  const vivas = items.filter((s) => s.status !== "sin_cobros")
  const dormidas = items.filter((s) => s.status === "sin_cobros")

  async function setStatus(s: Subscription, status: "cancelada" | "descartada"): Promise<void> {
    try {
      await patchSubscription(s.id, { status })
      toast.success(
        status === "cancelada"
          ? `${s.name}: cancelada`
          : `${s.name}: ya no se trata como suscripción`,
        {
          action: {
            label: "Deshacer",
            onClick: () =>
              void patchSubscription(s.id, { status: "activa" })
                .then(onChanged)
                .catch((e) => toast.error(`Suscripción: ${errMsg(e)}`)),
          },
        },
      )
      onChanged()
    } catch (e) {
      toast.error(`Suscripción: ${errMsg(e)}`)
    }
  }

  return (
    <Panel>
      <PanelHeader
        eyebrow="se repite"
        title={
          commitment.length > 0
            ? commitment.map((c) => `${money(c.monthly, c.currency)} al mes`).join(" · ")
            : vivas.length > 0
              ? `${vivas.length} cobros con cadencia`
              : "Sin suscripciones activas"
        }
        sub="Lo comprometido por mes y el próximo cobro de cada una. No se suman monedas distintas."
        right={
          <Button
            variant="outline"
            size="xs"
            onClick={() => setDialog({ editing: null, key: Date.now() })}
          >
            <Plus /> Agregar
          </Button>
        }
      />
      <PanelBody className="p-0">
        {items.length === 0 ? (
          <p className="px-4 py-3 text-xs text-muted-foreground">
            Aparecen solas cuando un recibo dice que el cobro se repite, o cuando hay dos cobros con
            ritmo. Si pagás algo que memex no ve, agregalo.
          </p>
        ) : (
          <>
            {vivas.length > 0 && (
              <ul className="divide-y divide-border/60">
                {vivas.map((s) => (
                  <Row key={s.id} s={s} onEdit={edit} onStatus={setStatus} />
                ))}
              </ul>
            )}
            {dormidas.length > 0 && (
              // Hace más de dos periodos que no se les ve un cobro. No es lo mismo que canceladas:
              // puede faltar el extracto del banco de esos meses. Por eso no cuentan en el total
              // de arriba ni se mezclan con las vivas, pero tampoco desaparecen: vos decidís.
              <details className="group border-t border-border/60">
                <summary className="flex cursor-pointer list-none items-center gap-1.5 px-4 py-2 text-xs text-muted-foreground hover:text-foreground">
                  <ChevronRight className="size-3.5 transition-transform group-open:rotate-90" />
                  {dormidas.length === 1
                    ? "1 sin cobros recientes"
                    : `${dormidas.length} sin cobros recientes`}
                  <span className="opacity-70">· ¿las cancelaste, o falta subir un extracto?</span>
                </summary>
                <ul className="divide-y divide-border/60 border-t border-border/60">
                  {dormidas.map((s) => (
                    <Row key={s.id} s={s} onEdit={edit} onStatus={setStatus} />
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
      </PanelBody>
      {dialog && (
        <SubscriptionDialog
          key={dialog.key}
          open
          editing={dialog.editing}
          currency={currency}
          onClose={() => setDialog(null)}
          onSaved={onChanged}
        />
      )}
    </Panel>
  )
}
