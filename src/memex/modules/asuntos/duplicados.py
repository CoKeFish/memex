"""Barrido de duplicados del catálogo: dos asuntos que son la misma cosa del mundo con otro nombre.

`gemelos` frena el duplicado en el momento de crear; esto revisa lo que ya está creado. Hace falta
porque el freno de creación ve un asunto propuesto contra el catálogo de ESE momento y con reglas
estrictas: el 2026-10-19 había cuatro pares vivos que nadie fundía —un asunto con el nombre del
otro como alias, cascarones sin evidencia cuyos mensajes ya estaban en el gemelo, y un proyecto
registrado dos veces con nombres sin una palabra en común, ambos del mismo grupo de chat—.

Dos etapas (pedido del dueño 2026-10-19: «primero elegir cuáles asuntos se van a evaluar en
general, y luego sí evaluar 1 a 1 los candidatos»):
1. SELECCIÓN: una llamada (codex, sin web) mira el catálogo entero de una vez —nombre, alias,
   descripción, cuándo ocurre, canal, padre— y elige qué asuntos PODRÍAN ser el mismo
   (`seleccionar`). Reemplaza a las pistas baratas (palabras en común, mismo chat, parecido por
   significado), que mandaban al juez decenas de pares obviamente distintos (53 de 105 asuntos
   el 2026-10-19) y gastaban la cuota antes de llegar a los duplicados reales. Nombre o alias
   igual entra siempre, sin depender de la selección. Un asunto y su subasunto no son par.
2. UNO A UNO: nombre o alias igual = el mismo, sin juez. Cada par elegido lo decide el juez
   atómico (`asuntos_judge`, el mismo de `gemelos`) viendo a los dos con su descripción, fechas
   y una muestra de mensajes. Sin cuota para la selección, solo corren los exactos.
3. Si es el mismo con confianza ≥ `MIN_CONFIDENCE`, `store.merge_asuntos` funde el de menos
   evidencia en el otro (evidencia, tareas, datos, notas y relaciones pasan; el nombre queda como
   alias). Después, las tareas de los fundidos se re-comparan (`recheck_duplicates`).
4. Un «distintos» se recuerda en el asunto (`metadata.gemelos_distintos`) con la evidencia que
   tenían: no se vuelve a preguntar hasta que alguno junte mensajes nuevos.

Por defecto propone (`apply=False`); el job `duplicados` lo corre aplicando.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from memex.core.localtime import local_today
from memex.core.observability import record_llm_call
from memex.db import connection
from memex.llm import ChatMessage, LLMClient, LLMDeferError, LLMError, LLMQuotaError
from memex.llm.config import LLMConfigError
from memex.llm.registry import aclose_llm
from memex.logging import get_logger
from memex.modules.asuntos import gemelos, store, subasuntos
from memex.modules.asuntos.planner import _binary
from memex.modules.tareas.judge import Verdict, parse_verdict
from memex.webcontext.client import WebContextError

_log = get_logger("memex.modules.asuntos.duplicados")

#: Más alto que el de creación (0,6): fundir dos asuntos existentes mueve mucha historia.
MIN_CONFIDENCE = 0.8
#: Cuántos pares llegan al juez por corrida (acota el gasto si el catálogo crece de golpe). La
#: primera corrida sobre el catálogo del dueño (2026-10-19) tuvo 120 pares; después solo llegan los
#: nuevos o los que juntaron mensajes (los «distintos» se recuerdan).
MAX_JUDGED = 200
#: La selección general (etapa 1): una llamada por corrida sobre el catálogo entero.
PURPOSE_SELECCION = "asuntos_duplicados_seleccion"
_SELECCION_TIMEOUT_S = 900.0
#: Un cerrado entra al barrido hasta este tiempo después de cerrar (un duplicado reciente).
_CLOSED_WINDOW = timedelta(days=60)
_MAX_TOKENS = 300

SYSTEM_PROMPT = (
    "Sos un juez de ASUNTOS personales (hilos de la vida de una persona: un evento al que va, un\n"
    "programa que cursa, un trámite, un viaje, un proyecto). Te doy DOS asuntos que ya existen en\n"
    "su catálogo, cada uno con su descripción, entidades, fechas y una muestra de sus mensajes.\n\n"
    "Decidí si son LA MISMA COSA DEL MUNDO registrada dos veces (con otro nombre, desde otro\n"
    "canal, otro remitente u otro idioma: el evento y la beca para ir a ese evento, el proyecto y\n"
    "el nombre que el grupo le da a ese mismo proyecto) o dos cosas DISTINTAS (otra edición u\n"
    "otra fecha del mismo programa, otro evento del mismo organizador, otro trámite parecido, dos\n"
    "citas distintas con el mismo profesional, dos reservas distintas del mismo viaje).\n"
    "Pistas: mismas fechas y mismo lugar = misma; fechas o ciudad distintas = distinta; el\n"
    "organizador, la comunidad o el chat en común NO alcanzan por sí solos.\n"
    "OJO con los requisitos: que uno sea un paso, un requisito o una parte del otro NO los hace\n"
    "el mismo asunto cuando ese paso es un trámite con vida propia (una prueba de nivel, un\n"
    "examen, la inscripción de materias, un documento que se entrega): son dos asuntos\n"
    "RELACIONADOS y van por separado. Son el mismo solo si los dos registros cuentan el MISMO\n"
    "proceso con otro nombre (la postulación y la confirmación del mismo evento; el proyecto y el\n"
    "nombre que el grupo le da a ese mismo proyecto). Un asunto SIN mensajes cuyo nombre describe\n"
    "al otro es un registro sobrante del mismo.\n\n"
    'Respondé SOLO con JSON: {"same": true | false, "confidence": 0.0-1.0, '
    '"reason": "<corta>"}.'
)


@dataclass(frozen=True)
class Par:
    a: int
    b: int
    motivo: str


@dataclass
class Decision:
    par: Par
    same: bool
    confidence: float
    reason: str
    exact: bool = False
    survivor: int | None = None
    absorbed: int | None = None
    applied: bool = False


@dataclass
class BarridoStats:
    asuntos: int = 0
    pares: int = 0
    recordados: int = 0
    juzgados: int = 0
    fundidos: int = 0
    sin_juez: int = 0
    #: Pares que quedaron para la próxima corrida porque el juez no tenía cuota.
    diferidos: int = 0
    #: Pares que eligió la selección general (etapa 1).
    seleccionados: int = 0
    #: False = la selección no pudo correr (sin cuota): esta vez solo los exactos.
    seleccion_ok: bool = True
    decisiones: list[Decision] = field(default_factory=list)


def _vivos(conn: Any, user_id: int) -> list[store.Asunto]:
    now = datetime.now(UTC)
    return [
        a
        for a in store.list_asuntos(
            conn, user_id, statuses=("candidato", "abierto", "inactivo", "cerrado"), limit=5000
        )
        if a.status != "cerrado"
        or (a.closed_at is not None and now - a.closed_at <= _CLOSED_WINDOW)
    ]


def _schema_seleccion() -> dict[str, Any]:
    sospecha = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "ids": {"type": "array", "items": {"type": "string"}},
            "motivo": {"type": "string"},
        },
        "required": ["ids", "motivo"],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"sospechas": {"type": "array", "items": sospecha}},
        "required": ["sospechas"],
    }


def build_seleccion_prompt(catalog_text: str, *, hoy: date) -> str:
    return (
        "Estos son los ASUNTOS de una persona: hilos de su vida (un curso, un viaje, un trámite, "
        "un proyecto, un evento), cada uno con su tipo, estado, nombre (y sus alias), "
        "descripción, cuándo ocurre, cuándo llegaron sus mensajes, canal principal y, si lo "
        "tiene, su padre.\n\n"
        f"Hoy es {hoy.isoformat()}.\n\n"
        f"{catalog_text}\n\n"
        "Tu tarea es el PRIMER FILTRO de una revisión de duplicados: elegí qué asuntos PODRÍAN "
        "ser la MISMA cosa del mundo registrada más de una vez (con otro nombre, desde otro "
        "canal, otro remitente u otro idioma). Después un juez revisa cada par uno a uno con sus "
        "mensajes: ante la duda incluí el caso, pero no listes lo que claramente es distinto.\n\n"
        "SÍ son sospechosos: el mismo curso, evento, proyecto o trámite con nombres distintos "
        "(el nombre del chat del grupo y el nombre formal; la postulación y la confirmación del "
        "mismo evento; una sigla y el nombre completo); un asunto casi sin mensajes cuyo nombre "
        "describe a otro.\n"
        "NO son sospechosos: un asunto y sus partes o requisitos (la prueba de nivel de un curso, "
        "la estadía de un viaje: eso son subasuntos, otra revisión); otra edición, otra fecha u "
        "otro ciclo del mismo programa cuando las fechas lo muestran; cosas que solo comparten "
        "institución, organizador, comunidad, chat o tema.\n\n"
        "Devolvé `sospechas`: cada una con `ids` (dos o más, «A12») de asuntos que podrían ser "
        "el mismo, y `motivo` corto. Si no hay, una lista vacía.\n"
    )


def parse_sospechas(raw: str, valid_ids: set[int]) -> list[Par]:
    """Cada sospecha (dos o más ids) se abre en pares: el juez decide de a dos."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        _log.warning("asuntos.duplicados.seleccion_json_invalido", chars=len(raw))
        return []
    out: dict[tuple[int, int], Par] = {}
    for g in (data.get("sospechas") if isinstance(data, dict) else None) or []:
        if not isinstance(g, dict):
            continue
        ids = sorted(
            {
                i
                for i in (subasuntos._parse_ref(str(x)) for x in (g.get("ids") or []))
                if i is not None and i in valid_ids
            }
        )
        motivo = " ".join(str(g.get("motivo") or "").split())[:200]
        for n, x in enumerate(ids):
            for y in ids[n + 1 :]:
                out.setdefault((x, y), Par(x, y, f"selección: {motivo}" if motivo else "selección"))
    return list(out.values())


async def _preguntar_seleccion(
    prompt: str, *, binary: Sequence[str] | None, timeout_s: float
) -> tuple[str, Any, int]:
    run = await subasuntos._ask_codex(
        prompt, binary=_binary(binary), timeout_s=timeout_s, schema=_schema_seleccion()
    )
    return run.last_message, run.usage, run.latency_ms


async def seleccionar(
    user_id: int,
    asuntos: Sequence[store.Asunto],
    *,
    ask: Any | None = None,
    binary: Sequence[str] | None = None,
    timeout_s: float = _SELECCION_TIMEOUT_S,
    today: date | None = None,
) -> list[Par] | None:
    """Etapa 1: qué pares del catálogo vale la pena juzgar. None = no se pudo (codex sin cuota o
    caído): esta corrida solo valen los exactos. `ask` reemplaza a codex (tests)."""
    if len(asuntos) < 2:
        return []
    ids = [a.id for a in asuntos]
    with connection() as conn:
        parents = store.parents_map(conn, user_id)
        channels = subasuntos._channels(conn, user_id, ids)
        hitos = subasuntos._hito_dates(conn, user_id, ids)
    prompt = build_seleccion_prompt(
        subasuntos.render_catalog(asuntos, parents, channels, hitos), hoy=today or local_today()
    )
    try:
        if ask is not None:
            raw, usage, latency = await ask(prompt), None, 0
        else:
            raw, usage, latency = await _preguntar_seleccion(
                prompt, binary=binary, timeout_s=timeout_s
            )
    except WebContextError as exc:
        _log.warning("asuntos.duplicados.seleccion_diferida", user_id=user_id, error=str(exc)[:200])
        return None
    pares = parse_sospechas(raw, set(ids))
    if usage is not None:
        record_llm_call(
            user_id=user_id,
            purpose=PURPOSE_SELECCION,
            model="codex/default",
            prompt_tokens=usage.input_tokens,
            completion_tokens=usage.output_tokens,
            cache_hit_tokens=usage.cached_input_tokens,
            cost_usd=Decimal("0"),  # codex: suscripción
            latency_ms=latency,
            status="ok",
            metadata={"asuntos": len(asuntos), "pares": len(pares)},
            response_text=raw[:4000],
        )
    _log.info(
        "asuntos.duplicados.seleccion", user_id=user_id, asuntos=len(asuntos), pares=len(pares)
    )
    return pares


def exact_pairs(asuntos: Sequence[store.Asunto]) -> list[Par]:
    """Nombre o alias igual: entra siempre, con o sin selección (y se funde sin juez)."""
    return [
        Par(min(a.id, b.id), max(a.id, b.id), "mismo nombre o alias")
        for i, a in enumerate(asuntos)
        for b in asuntos[i + 1 :]
        if _is_exact(a, b)
    ]


def juntar_pares(
    exactos: Sequence[Par],
    elegidos: Sequence[Par],
    asuntos: Sequence[store.Asunto],
    parents: dict[int, int],
) -> list[Par]:
    """Exactos primero; fuera los pares de dos cerrados y los de un asunto con su subasunto."""
    pares: dict[tuple[int, int], Par] = {}
    for p in [*exactos, *elegidos]:
        pares.setdefault((p.a, p.b), p)
    # Dos CERRADOS no se comparan: fundir dos cosas terminadas no le sirve a nadie (pedido del
    # dueño, 2026-10-19). Un cerrado sí cuenta frente a uno vivo: lo nuevo sobre algo terminado.
    cerrado = {a.id for a in asuntos if a.status == "cerrado"}
    return [
        p
        for p in pares.values()
        if not (p.a in cerrado and p.b in cerrado)
        and parents.get(p.a) != p.b
        and parents.get(p.b) != p.a
    ]


def _is_exact(a: store.Asunto, b: store.Asunto) -> bool:
    na = {store.normalize_name(a.name), *(store.normalize_name(x) for x in a.aliases)}
    nb = {store.normalize_name(b.name), *(store.normalize_name(x) for x in b.aliases)}
    return bool(na & nb)


def _sample(conn: Any, user_id: int, asunto_id: int) -> list[str]:
    rows = conn.execute(
        text(
            """
            SELECT i.occurred_at,
                   COALESCE(NULLIF(i.payload->>'chat_title', ''), i.payload->'from'->>'name',
                            i.payload->'from'->>'email', '') AS quien,
                   COALESCE(NULLIF(i.payload->>'subject', ''),
                            left(regexp_replace(COALESCE(i.payload->>'text', ''), '\\s+', ' ', 'g'),
                                 140)) AS que
              FROM mod_asuntos_evidence e JOIN inbox i ON i.id = e.inbox_id
             WHERE e.user_id = :u AND e.asunto_id = :a AND e.status <> 'rejected'
               AND length(COALESCE(i.payload->>'subject', i.payload->>'text', '')) > 25
             ORDER BY i.occurred_at DESC LIMIT 6
            """
        ),
        {"u": user_id, "a": asunto_id},
    ).all()
    return [f"[{r[0]:%Y-%m-%d}] {str(r[1])[:30]}: {str(r[2])[:140]}" for r in rows if r[0]]


def render(a: store.Asunto, sa: Sequence[str], b: store.Asunto, sb: Sequence[str]) -> str:
    def bloque(tag: str, x: store.Asunto, sample: Sequence[str]) -> list[str]:
        first = x.first_signal_at.date().isoformat() if x.first_signal_at else "?"
        last = x.last_signal_at.date().isoformat() if x.last_signal_at else "?"
        alias = f" (alias: {', '.join(x.aliases[:3])})" if x.aliases else ""
        return [
            f"({tag})",
            f"  nombre: {x.name}{alias}",
            f"  tipo: {x.kind} · estado del ciclo: {x.status}",
            f"  descripción: {x.description[:300] or '—'}",
            f"  entidades: {', '.join(x.entities[:8]) or '—'}",
            f"  señal: {x.evidence_count} mensajes, {first} → {last}",
            f"  estado vigente: {x.state_text[:200] or '—'}",
            "  muestra de mensajes: " + ("; ".join(sample[:6]) or "— (sin mensajes)"),
        ]

    return "\n".join([*bloque("A", a, sa), "", *bloque("B", b, sb)])


def _remembered(a: store.Asunto, b: store.Asunto, meta_a: dict[str, Any]) -> bool:
    """El par ya se juzgó distinto y ninguno juntó mensajes desde entonces."""
    prev = (meta_a.get("gemelos_distintos") or {}).get(str(b.id))
    if not isinstance(prev, dict):
        return False
    return prev.get("ev") == [a.evidence_count, b.evidence_count]


def _metadata(conn: Any, user_id: int, ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    rows = conn.execute(
        text("SELECT id, metadata FROM mod_asuntos WHERE user_id = :u AND id = ANY(:ids)"),
        {"u": user_id, "ids": list(ids)},
    ).all()
    return {int(r[0]): dict(r[1] or {}) for r in rows}


def _remember_distinct(
    conn: Any, user_id: int, a: store.Asunto, b: store.Asunto, d: Decision
) -> None:
    entry = {
        str(b.id): {
            "ev": [a.evidence_count, b.evidence_count],
            "confidence": d.confidence,
            "reason": d.reason[:200],
            "at": datetime.now(UTC).isoformat(),
        }
    }
    conn.execute(
        text(
            "UPDATE mod_asuntos SET metadata = jsonb_set(metadata, '{gemelos_distintos}', "
            "COALESCE(metadata->'gemelos_distintos', '{}'::jsonb) || CAST(:e AS JSONB)) "
            "WHERE user_id = :u AND id = :a"
        ),
        {"u": user_id, "a": a.id, "e": json.dumps(entry, ensure_ascii=False)},
    )


def _survivor(a: store.Asunto, b: store.Asunto) -> tuple[int, int]:
    """Queda el de más evidencia; a igual evidencia, el más viejo."""
    if (a.evidence_count, -a.id) >= (b.evidence_count, -b.id):
        return a.id, b.id
    return b.id, a.id


async def judge_pair(
    llm: LLMClient, a: store.Asunto, sa: Sequence[str], b: store.Asunto, sb: Sequence[str]
) -> tuple[Verdict, Any]:
    msgs = [ChatMessage("system", SYSTEM_PROMPT), ChatMessage("user", render(a, sa, b, sb))]
    result = await llm.complete(
        msgs, response_format="json_object", temperature=0.0, max_tokens=_MAX_TOKENS
    )
    return parse_verdict(result.content), result


async def barrer(
    user_id: int,
    *,
    apply: bool = False,
    judge: LLMClient | None = None,
    ask: Any | None = None,
    binary: Sequence[str] | None = None,
) -> BarridoStats:
    """Revisa todo el catálogo vivo en busca de asuntos duplicados: primero elige qué pares
    evaluar (`seleccionar`, el catálogo entero de una vez) y después juzga cada uno. `judge`
    reemplaza al juez y `ask` a la selección (tests). Con `apply=False` solo propone."""
    stats = BarridoStats()
    with connection() as conn:
        vivos = _vivos(conn, user_id)
        meta = _metadata(conn, user_id, [a.id for a in vivos])
        parents = store.parents_map(conn, user_id)
    stats.asuntos = len(vivos)
    elegidos = await seleccionar(user_id, vivos, ask=ask, binary=binary)
    stats.seleccion_ok = elegidos is not None
    stats.seleccionados = len(elegidos or [])
    pares = juntar_pares(exact_pairs(vivos), elegidos or [], vivos, parents)
    by_id = {a.id: a for a in vivos}
    stats.pares = len(pares)
    llm = judge
    own_llm = False
    absorbed: set[int] = set()
    fundidos: list[int] = []
    #: Sin juez (sin proveedor o sin cuota) solo valen los exactos; el resto queda para mañana.
    juez_ok = True
    try:
        for par in pares:
            if par.a in absorbed or par.b in absorbed:
                continue
            a, b = by_id[par.a], by_id[par.b]
            if _remembered(a, b, meta.get(a.id, {})):
                stats.recordados += 1
                continue
            if _is_exact(a, b):
                d = Decision(par, True, 1.0, "mismo nombre o alias", exact=True)
            else:
                if not juez_ok or stats.juzgados >= MAX_JUDGED:
                    stats.diferidos += 1
                    continue
                if llm is None:
                    try:
                        llm = gemelos._judge_client(user_id)
                        own_llm = True
                    except LLMConfigError:
                        _log.warning("asuntos.duplicados.sin_juez", user_id=user_id)
                        juez_ok = False
                        stats.sin_juez += 1
                        continue
                with connection() as conn:
                    sa, sb = _sample(conn, user_id, a.id), _sample(conn, user_id, b.id)
                try:
                    verdict, result = await judge_pair(llm, a, sa, b, sb)
                except LLMDeferError as exc:
                    # Codex sin cuota: lo que necesita juez queda para la próxima corrida (decisión
                    # del dueño 2026-10-02); los exactos siguen.
                    _log.warning(
                        "asuntos.duplicados.diferido", user_id=user_id, error=str(exc)[:200]
                    )
                    juez_ok = False
                    stats.diferidos += 1
                    continue
                except LLMQuotaError:
                    raise
                except LLMError as exc:
                    _log.warning(
                        "asuntos.duplicados.llm_error", par=[a.id, b.id], error=str(exc)[:200]
                    )
                    continue
                stats.juzgados += 1
                d = Decision(par, verdict.same, verdict.confidence, verdict.reason)
                record_llm_call(
                    user_id=user_id,
                    purpose=gemelos.PURPOSE,
                    model=result.model,
                    prompt_tokens=result.usage.prompt_tokens,
                    completion_tokens=result.usage.completion_tokens,
                    cost_usd=result.cost_usd,
                    latency_ms=result.latency_ms,
                    status="ok",
                    cache_hit_tokens=result.usage.cache_hit_tokens,
                    metadata={
                        "kind": "barrido",
                        "a": a.id,
                        "b": b.id,
                        "motivo": par.motivo,
                        "same": verdict.same,
                        "confidence": verdict.confidence,
                        "applied": apply and verdict.same and verdict.confidence >= MIN_CONFIDENCE,
                    },
                    response_text=result.content,
                )
            stats.decisiones.append(d)
            if d.same and d.confidence >= MIN_CONFIDENCE:
                d.survivor, d.absorbed = _survivor(a, b)
                if apply:
                    with connection() as conn:
                        d.applied = store.merge_asuntos(
                            conn, user_id, survivor_id=d.survivor, absorbed_id=d.absorbed
                        )
                    if d.applied:
                        stats.fundidos += 1
                        absorbed.add(d.absorbed)
                        fundidos.append(d.survivor)
                        _log.info(
                            "asuntos.duplicados.fundido",
                            user_id=user_id,
                            survivor=d.survivor,
                            absorbed=d.absorbed,
                            motivo=par.motivo,
                            exact=d.exact,
                        )
            elif apply and not d.same:
                with connection() as conn:
                    _remember_distinct(conn, user_id, a, b, d)
    finally:
        if own_llm and llm is not None:
            await aclose_llm(llm)
    if apply and fundidos:
        # Ahora las tareas de los dos asuntos viven juntas: re-compararlas.
        from memex.modules.tareas.extract import recheck_duplicates

        await recheck_duplicates(user_id, asunto_ids=fundidos)
    _log.info(
        "asuntos.duplicados.listo",
        user_id=user_id,
        asuntos=stats.asuntos,
        pares=stats.pares,
        recordados=stats.recordados,
        juzgados=stats.juzgados,
        fundidos=stats.fundidos,
        diferidos=stats.diferidos,
        applied=apply,
    )
    return stats


__all__ = [
    "MIN_CONFIDENCE",
    "BarridoStats",
    "Decision",
    "Par",
    "barrer",
    "build_seleccion_prompt",
    "exact_pairs",
    "juntar_pares",
    "parse_sospechas",
    "render",
    "seleccionar",
]
