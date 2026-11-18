// Los preparativos de los próximos días para la app, con lo marcado en este dispositivo aplicado al
// instante (marcar no vuelve a pedir la agenda; cambiar una regla sí, porque cambia qué se genera).
import { useMemo } from "react"
import { fetchPreparativos, usePreparativosVersion, versionDeReglas, vistaPreparativos } from "@/data/preparativos"
import type { Preparativo } from "@/lib/preparativos"
import { useAsync } from "@/lib/use-async"
import { hoyIso } from "./dias"
import { useRecarga } from "./recarga"

export function usePreparativos(): { items: Preparativo[] | null; error: string | null; reload: () => void } {
  const hoy = hoyIso()
  const { version } = useRecarga()
  const v = usePreparativosVersion()
  const reglas = versionDeReglas()
  const base = useAsync(() => fetchPreparativos(hoy), [hoy, version, reglas])
  const items = useMemo(
    () => (base.data ? vistaPreparativos(base.data) : null),
    // `v` cambia al marcar o agregar: se recalcula la vista sin volver a pedir nada.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [base.data, v],
  )
  return { items, error: base.error, reload: base.reload }
}

/** Los preparativos de UNA ocurrencia de un evento. */
export function deEvento(items: Preparativo[] | null, eventoId: number, dia: string): Preparativo[] {
  return (items ?? []).filter((p) => p.para.id === eventoId && p.para.dia === dia)
}
