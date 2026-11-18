"""Subasuntos: agrupar bajo un mismo asunto lo que la persona vive como UNA cosa.

El dueño (2026-10-19): «lo de Lisboa debe ser un solo asunto y veo un montón de cosas separadas que
pertenecen al mismo asunto». El asignador decide mensaje a mensaje y abre un asunto por cada pieza
con vida propia (la beca, cada estadía, la conferencia, la prueba de nivel), lo cual está bien:
cada pieza tiene sus fechas, sus pagos y su cierre. Lo que faltaba es el PARAGUAS: el viaje que las
contiene, el programa del que la prueba es requisito.

Un subasunto es un asunto con un padre (`store.set_parent`: relación `parte_de`, un solo padre,
sin ciclos). Este agrupador mira el catálogo vivo de una vez (codex, sin web) y
propone grupos: un padre existente o uno NUEVO (lo crea), y sus hijos.

Reglas:
1. Solo lo que la persona nombraría como una sola cosa («el viaje a Lisboa», «el grado»). Compartir
   institución o tema NO alcanza: los eventos de la universidad no son un grupo.
2. Un padre nuevo necesita al menos dos hijos; si ya existe el asunto paraguas, se usa ese.
3. No se mueve un subasunto que el dueño o el agente pusieron a mano, ni se vuelve a meter uno que
   el dueño sacó (arista `rejected`).
4. Por defecto propone; `apply=True` crea y cuelga lo que tenga confianza ≥ `MIN_CONFIDENCE`.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import text

from memex.core.localtime import local_today
from memex.core.observability import record_llm_call
from memex.db import connection
from memex.logging import get_logger
from memex.modules.asuntos import store
from memex.modules.asuntos.planner import _binary
from memex.webcontext._codex_subprocess import CodexRun, run_codex

_log = get_logger("memex.modules.asuntos.subasuntos")

PURPOSE = "asuntos_agrupar"
MIN_CONFIDENCE = 0.75
_DEFAULT_TIMEOUT_S = 900.0
_CLOSED_WINDOW = timedelta(days=60)
#: Quién puso una arista padre que el agrupador NO mueve.
_PROTECTED_SOURCES = frozenset({"manual", "agent"})


@dataclass(frozen=True)
class Grupo:
    padre_id: int | None
    nuevo_nombre: str
    nuevo_tipo: str
    nuevo_descripcion: str
    hijos: tuple[int, ...]
    relacion: str
    confianza: float
    razon: str


@dataclass
class Aplicado:
    grupo: Grupo
    padre_id: int | None = None
    creado: bool = False
    colgados: list[int] = field(default_factory=list)
    saltados: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class AgruparStats:
    asuntos: int = 0
    grupos: list[Grupo] = field(default_factory=list)
    aplicados: list[Aplicado] = field(default_factory=list)
    dry_run: bool = True


def _schema() -> dict[str, Any]:
    grupo = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "padre": {"type": "string"},
            "nuevo_nombre": {"type": "string"},
            "nuevo_tipo": {"type": "string"},
            "nuevo_descripcion": {"type": "string"},
            "hijos": {"type": "array", "items": {"type": "string"}},
            "relacion": {"type": "string"},
            "confianza": {"type": "number"},
            "razon": {"type": "string"},
        },
        "required": [
            "padre",
            "nuevo_nombre",
            "nuevo_tipo",
            "nuevo_descripcion",
            "hijos",
            "relacion",
            "confianza",
            "razon",
        ],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"grupos": {"type": "array", "items": grupo}},
        "required": ["grupos"],
    }


def _catalog(conn: Any, user_id: int) -> list[store.Asunto]:
    now = datetime.now(UTC)
    return [
        a
        for a in store.list_asuntos(
            conn, user_id, statuses=("candidato", "abierto", "inactivo", "cerrado"), limit=5000
        )
        if a.status != "cerrado"
        or (a.closed_at is not None and now - a.closed_at <= _CLOSED_WINDOW)
    ]


def _channels(conn: Any, user_id: int, ids: Sequence[int]) -> dict[int, str]:
    """El chat o remitente principal de cada asunto (una pista de qué va con qué)."""
    rows = conn.execute(
        text(
            """
            SELECT DISTINCT ON (asunto_id) asunto_id, canal FROM (
              SELECT e.asunto_id,
                     COALESCE(NULLIF(i.payload->>'chat_title', ''),
                              split_part(lower(i.payload->'from'->>'email'), '@', 2), '') AS canal,
                     count(*) AS n
                FROM mod_asuntos_evidence e JOIN inbox i ON i.id = e.inbox_id
               WHERE e.user_id = :u AND e.asunto_id = ANY(:ids) AND e.status <> 'rejected'
               GROUP BY 1, 2) x
            WHERE canal <> '' ORDER BY asunto_id, n DESC
            """
        ),
        {"u": user_id, "ids": list(ids)},
    ).all()
    return {int(a): str(c) for a, c in rows}


def _hito_dates(conn: Any, user_id: int, ids: Sequence[int]) -> dict[int, tuple[date, date]]:
    """Cuándo OCURRE cada asunto (sus hitos fechados), no cuándo llegaron los mensajes: la
    estadía del 1 de noviembre se reservó el 15 de octubre."""
    rows = conn.execute(
        text(
            "SELECT asunto_id, MIN(hito_date), MAX(hito_date) FROM mod_asuntos_evidence "
            "WHERE user_id = :u AND asunto_id = ANY(:ids) AND status <> 'rejected' "
            "AND hito_date IS NOT NULL GROUP BY 1"
        ),
        {"u": user_id, "ids": list(ids)},
    ).all()
    return {int(a): (lo, hi) for a, lo, hi in rows}


def render_catalog(
    asuntos: Sequence[store.Asunto],
    parents: dict[int, int],
    channels: dict[int, str],
    hitos: dict[int, tuple[date, date]] | None = None,
) -> str:
    hitos = hitos or {}
    lines = []
    for a in asuntos:
        first = a.first_signal_at.date().isoformat() if a.first_signal_at else "?"
        last = a.last_signal_at.date().isoformat() if a.last_signal_at else "?"
        padre = f" · subasunto de A{parents[a.id]}" if a.id in parents else ""
        canal = f" · canal: {channels[a.id]}" if a.id in channels else ""
        cuando = ""
        if a.id in hitos:
            lo, hi = hitos[a.id]
            cuando = f" · ocurre: {lo.isoformat()}" + (f" a {hi.isoformat()}" if hi != lo else "")
        if a.due_on:
            cuando += f" · plazo: {a.due_on.isoformat()}"
        desc = " ".join((a.description or "").split())[:180]
        alias = f" (alias: {', '.join(a.aliases[:4])})" if a.aliases else ""
        lines.append(
            f"A{a.id} [{a.kind}, {a.status}] {a.name}{alias} — {desc or 'sin descripción'}{cuando} "
            f"(mensajes {first} → {last}, {a.evidence_count}{canal}){padre}"
        )
    return "\n".join(lines)


def build_prompt(catalog_text: str, *, hoy: date, ciudad: str = "") -> str:
    kinds = ", ".join(sorted(store.KINDS))
    vive = f"La persona vive en {ciudad}.\n" if ciudad else ""
    return (
        "Estos son los ASUNTOS de una persona: hilos de su vida (un viaje, un programa que cursa, "
        "un trámite, un proyecto, un evento), cada uno con su tipo, estado, descripción, cuándo "
        "ocurre (sus fechas), cuándo llegaron sus mensajes, canal principal y, si ya lo tiene, su "
        "padre.\n\n"
        f"Hoy es {hoy.isoformat()}. {vive}\n"
        f"{catalog_text}\n\n"
        "Tu tarea: proponer SUBASUNTOS. Un grupo es un asunto PADRE (el paraguas) y sus HIJOS: "
        "piezas con vida propia que la persona vive como parte de esa misma cosa. Ejemplos: el "
        "viaje (padre) con sus vuelos, sus estadías y el evento al que va; el programa (padre) "
        "con la prueba de nivel que fue requisito para entrar; el proceso de titulación (padre) "
        "con los exámenes que pide.\n\n"
        "REGLAS:\n"
        "1. Solo agrupá lo que la persona nombraría como UNA sola cosa («el viaje a Lisboa», «el "
        "grado»). Compartir institución, organizador, comunidad o tema NO alcanza: los eventos "
        "de una misma institución, los trámites con una misma empresa o los cursos de una misma "
        "plataforma no son un "
        "grupo si cada uno es independiente.\n"
        "2. PRIMERO buscá el paraguas en el catálogo: casi siempre ya existe, y con el nombre "
        "de lo que ORIGINÓ o ENMARCA al resto, no con el nombre del conjunto. El asunto que es el "
        "motivo, el marco o la financiación de los demás (la postulación, la beca, la invitación, "
        "la inscripción, el contrato, la convocatoria) es el padre de las piezas que existen por "
        "él (los traslados, los alojamientos, las sesiones, los pagos, los requisitos). Si existe, "
        "`padre` es su id («A12»). Solo si ninguno cumple ese papel, `padre` = «nuevo» y das "
        f"`nuevo_nombre` (corto, como lo diría la persona), `nuevo_tipo` (uno de: {kinds}) y "
        "`nuevo_descripcion` (una línea). Un padre nuevo necesita al menos DOS hijos.\n"
        "3. `hijos`: los ids («A3»). No pongas como hijo a un asunto que ya es subasunto de otro, "
        "salvo que el padre actual esté claramente mal; no armes ciclos.\n"
        "4. `relacion`: siempre «parte_de».\n"
        "5. VIAJES: los traslados (vuelos, trenes, buses) y los alojamientos cuyas fechas quedan "
        "pegadas a un evento o estancia FUERA de la ciudad de la persona forman parte de ese mismo "
        "viaje, aunque sean en otra ciudad o país (llegar antes, seguir de paseo después). Van "
        "dentro del asunto que es el motivo del viaje.\n"
        "6. Dos asuntos que son el MISMO registrado dos veces no son un grupo (eso es otra "
        "revisión): no los propongas.\n"
        "7. `confianza` 0-1 y `razon` corta. Si no hay grupos claros, devolvé una lista vacía.\n"
    )


def _parse_ref(raw: str) -> int | None:
    raw = raw.strip().upper().lstrip("A")
    return int(raw) if raw.isdigit() else None


def parse_grupos(raw: str, valid_ids: set[int]) -> list[Grupo]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        _log.warning("asuntos.agrupar.json_invalido", chars=len(raw))
        return []
    out: list[Grupo] = []
    for g in (data.get("grupos") if isinstance(data, dict) else None) or []:
        if not isinstance(g, dict):
            continue
        padre_raw = str(g.get("padre") or "").strip()
        padre_id = None if padre_raw.lower() == "nuevo" else _parse_ref(padre_raw)
        if padre_id is not None and padre_id not in valid_ids:
            continue
        hijos = tuple(
            h
            for h in (_parse_ref(str(x)) for x in (g.get("hijos") or []))
            if h is not None and h in valid_ids and h != padre_id
        )
        nombre = " ".join(str(g.get("nuevo_nombre") or "").split())[:120]
        if padre_id is None and (not nombre or len(hijos) < 2):
            continue
        if not hijos:
            continue
        tipo = str(g.get("nuevo_tipo") or "otro").strip().lower()
        relacion = str(g.get("relacion") or "parte_de").strip().lower()
        try:
            conf = max(0.0, min(1.0, float(g.get("confianza") or 0)))
        except (TypeError, ValueError):
            conf = 0.0
        out.append(
            Grupo(
                padre_id=padre_id,
                nuevo_nombre=nombre,
                nuevo_tipo=tipo if tipo in store.KINDS else "otro",
                nuevo_descripcion=" ".join(str(g.get("nuevo_descripcion") or "").split())[:400],
                hijos=hijos,
                relacion=relacion if relacion in store.PARENT_TYPES else "parte_de",
                confianza=conf,
                razon=" ".join(str(g.get("razon") or "").split())[:300],
            )
        )
    return out


def _rejected(conn: Any, user_id: int) -> set[tuple[int, int]]:
    rows = conn.execute(
        text(
            "SELECT src_asunto_id, dst_asunto_id FROM mod_asuntos_relations WHERE user_id = :u "
            "AND status = 'rejected' AND relation_type = ANY(:t)"
        ),
        {"u": user_id, "t": list(store.PARENT_TYPES)},
    ).all()
    return {(int(a), int(b)) for a, b in rows}


def aplicar_grupo(conn: Any, user_id: int, g: Grupo) -> Aplicado:
    res = Aplicado(grupo=g)
    rejected = _rejected(conn, user_id)
    padre = g.padre_id
    candidatos: list[int] = []
    for h in g.hijos:
        current = store.parent_of(conn, user_id, h)
        if current is not None and current[2] in _PROTECTED_SOURCES and current[0] != padre:
            res.saltados.append((h, "su padre lo puso el dueño"))
            continue
        if padre is not None and (h, padre) in rejected:
            res.saltados.append((h, "el dueño lo sacó de ese padre"))
            continue
        candidatos.append(h)
    if not candidatos or (padre is None and len(candidatos) < 2):
        return res
    if padre is None:
        padre = store.create_asunto(
            conn,
            user_id,
            name=g.nuevo_nombre,
            kind=g.nuevo_tipo,
            description=g.nuevo_descripcion,
            status="abierto",
        )
        res.creado = True
    res.padre_id = padre
    for h in candidatos:
        try:
            if store.set_parent(
                conn,
                user_id,
                h,
                padre,
                relation_type=g.relacion,
                source="curator",
                confidence=g.confianza,
            ):
                res.colgados.append(h)
        except ValueError as exc:
            res.saltados.append((h, str(exc)))
    return res


async def _ask_codex(
    prompt: str,
    *,
    binary: Sequence[str],
    timeout_s: float,
    schema: dict[str, Any] | None = None,
) -> CodexRun:
    sandbox = os.environ.get("MEMEX_CODEX_SANDBOX", "read-only")
    with tempfile.TemporaryDirectory(prefix="memex-asuntos-agrupar-") as tmp:
        schema_file = Path(tmp) / "schema.json"
        schema_file.write_text(json.dumps(schema or _schema()), encoding="utf-8")
        return await run_codex(
            binary,
            prompt,
            extra_args=["--output-schema", str(schema_file)],
            sandbox=sandbox,
            timeout_s=timeout_s,
        )


async def agrupar(
    user_id: int,
    *,
    apply: bool = False,
    ciudad: str = "Bogotá, Colombia",
    ask: Any | None = None,
    binary: Sequence[str] | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    today: date | None = None,
) -> AgruparStats:
    """Propone (y con `apply` arma) los subasuntos del catálogo vivo. `ask` reemplaza a codex."""
    stats = AgruparStats(dry_run=not apply)
    with connection() as conn:
        cat = _catalog(conn, user_id)
        parents = store.parents_map(conn, user_id)
        channels = _channels(conn, user_id, [a.id for a in cat])
        hitos = _hito_dates(conn, user_id, [a.id for a in cat])
    stats.asuntos = len(cat)
    if len(cat) < 2:
        return stats
    prompt = build_prompt(
        render_catalog(cat, parents, channels, hitos), hoy=today or local_today(), ciudad=ciudad
    )
    if ask is not None:
        raw, usage, latency = await ask(prompt), None, 0
    else:
        run = await _ask_codex(prompt, binary=_binary(binary), timeout_s=timeout_s)
        raw, usage, latency = run.last_message, run.usage, run.latency_ms
    stats.grupos = parse_grupos(raw, {a.id for a in cat})
    if usage is not None:
        record_llm_call(
            user_id=user_id,
            purpose=PURPOSE,
            model="codex/default",
            prompt_tokens=usage.input_tokens,
            completion_tokens=usage.output_tokens,
            cache_hit_tokens=usage.cached_input_tokens,
            cost_usd=Decimal("0"),  # codex: suscripción
            latency_ms=latency,
            status="ok",
            metadata={"asuntos": len(cat), "grupos": len(stats.grupos)},
        )
    if apply:
        for g in stats.grupos:
            if g.confianza < MIN_CONFIDENCE:
                continue
            with connection() as conn:
                stats.aplicados.append(aplicar_grupo(conn, user_id, g))
    _log.info(
        "asuntos.agrupar.listo",
        user_id=user_id,
        asuntos=stats.asuntos,
        grupos=len(stats.grupos),
        aplicados=len(stats.aplicados),
        dry_run=stats.dry_run,
    )
    return stats


__all__ = [
    "MIN_CONFIDENCE",
    "AgruparStats",
    "Aplicado",
    "Grupo",
    "agrupar",
    "aplicar_grupo",
    "build_prompt",
    "parse_grupos",
    "render_catalog",
]
