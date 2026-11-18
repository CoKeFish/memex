// «Cómo te llamás»: lo que memex necesita saber para reconocerte cuando OTRO te nombra o cuando el
// texto es un acta con responsables. Sin esto no podía saber cuál de los nombres eras vos: tomaba
// como tuyas las tareas de otros y descartaba las tuyas.

import { useState } from "react"
import { toast } from "sonner"
import { UserRound } from "lucide-react"
import { Panel, PanelBody, PanelHeader } from "@/components/common/panel"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { fetchOwnerProfile, saveOwnerProfile, type OwnerProfile } from "@/data"
import { useAsync } from "@/lib/use-async"

const MAX_NAMES = 8
const MAX_ABOUT = 600

/** «Ana, Anita , ana» → ["Ana", "Anita"]: sin vacíos ni repetidos, en el orden escrito. */
function parseNames(raw: string): string[] {
  const seen = new Set<string>()
  const out: string[] = []
  for (const part of raw.split(",")) {
    const name = part.trim().replace(/\s+/g, " ")
    if (name && !seen.has(name.toLowerCase())) {
      seen.add(name.toLowerCase())
      out.push(name)
    }
  }
  return out
}

function Form({ initial, onSaved }: { initial: OwnerProfile; onSaved: () => void }) {
  const [names, setNames] = useState(initial.names.join(", "))
  const [about, setAbout] = useState(initial.about)
  const [busy, setBusy] = useState(false)
  const parsed = parseNames(names)
  const dirty = parsed.join("|") !== initial.names.join("|") || about.trim() !== initial.about
  const valid = parsed.length <= MAX_NAMES && about.length <= MAX_ABOUT

  async function save(): Promise<void> {
    setBusy(true)
    try {
      await saveOwnerProfile({ names: parsed, about: about.trim() })
      toast.success("Perfil guardado", {
        description: "Vale para lo que se lea de ahora en adelante.",
      })
      onSaved()
    } catch (e) {
      toast.error(`Perfil: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-3">
      <div className="grid gap-1.5">
        <Label htmlFor="owner-names">Cómo te nombran</Label>
        <Input
          id="owner-names"
          value={names}
          onChange={(e) => setNames(e.target.value)}
          placeholder="Nombre, apodo, nombre completo"
        />
        <p className="text-[11px] text-muted-foreground">
          Separados por coma, del más usado al menos. Incluí apodos: es como te escriben los demás.
        </p>
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="owner-about">Algo que ayude a entender tus mensajes (opcional)</Label>
        <Textarea
          id="owner-about"
          rows={3}
          value={about}
          maxLength={MAX_ABOUT}
          onChange={(e) => setAbout(e.target.value)}
          placeholder="A qué te dedicás, con quién trabajás, qué estás estudiando."
        />
      </div>
      <div className="flex items-center justify-between gap-3">
        <span className="text-[11px] text-muted-foreground">
          {parsed.length > MAX_NAMES ? `A lo sumo ${MAX_NAMES} nombres.` : ""}
        </span>
        <Button size="sm" disabled={busy || !dirty || !valid} onClick={() => void save()}>
          Guardar
        </Button>
      </div>
    </div>
  )
}

export function OwnerProfilePanel() {
  const { data, error, reload } = useAsync(fetchOwnerProfile, [])
  return (
    <Panel>
      <PanelHeader
        eyebrow="cuenta · quién sos"
        title="Cómo te llamás"
        sub="memex lo usa para reconocerte cuando otro te nombra o un documento reparte tareas por nombre."
        right={<UserRound className="size-4 text-muted-foreground" />}
      />
      <PanelBody>
        {error ? (
          <p className="text-xs text-status-error">No se pudo cargar el perfil: {error}</p>
        ) : data ? (
          // `key`: al guardar se recarga y el formulario arranca con lo guardado.
          <Form key={`${data.names.join("|")}#${data.about}`} initial={data} onSaved={reload} />
        ) : (
          <p className="text-xs text-muted-foreground">Cargando…</p>
        )}
      </PanelBody>
    </Panel>
  )
}
