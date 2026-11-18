"""Gemelos de asuntos: «UNA COSA DEL MUNDO, UN REGISTRO» aplicado al momento en que el asignador
propone abrir un asunto nuevo.

Por qué (2026-09-25): el asignador tenía en el catálogo «Beca Solsticio 2026 (FIB)» (abierto, con
la descripción «beca de FIB para HackSolsticio 2026, Lisboa 25-26 de octubre») y aun así abrió
«HackSolsticio Lisbon 2026» cuando llegó la confirmación del organizador. Nada lo frenaba: el
único chequeo de duplicados era el curador diario (apagado por el dueño) y su regla léxica
tampoco habría emparejado los dos nombres. Después las tareas se duplicaron en cada asunto.

Qué hace: ANTES de crear un asunto nuevo, lo contrasta con el catálogo vigente con reglas
baratas (nombre o alias igual; entidades en común; tokens distintivos en común; vecinos por
SIGNIFICADO con `memex.semantic`) y, si hay sospecha, un juez atómico (`asuntos_judge`, codex)
decide si es la misma cosa del mundo vista desde otro canal. Si lo es, el ref `nuevo:N` del lote
se redirige al asunto existente (su evidencia, hito, estado y relaciones van ahí; el nombre
propuesto queda como alias). El parecido semántico NUNCA decide solo: medido sobre los asuntos
del dueño, dos hackathons distintos puntúan 0,83 y el par duplicado real 0,81."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from memex.config import settings
from memex.core.observability import record_llm_call
from memex.db import connection
from memex.llm import ChatMessage, LLMClient, LLMDeferError, LLMError, LLMQuotaError, LLMResult
from memex.llm.config import LLMConfigError
from memex.llm.registry import aclose_llm, build_llm_client
from memex.logging import get_logger
from memex.modules.asuntos import store
from memex.modules.asuntos.candidatos import SLUG_ASUNTOS, ficha_text, refresh_asunto_vectors
from memex.modules.tareas.judge import Verdict, parse_verdict
from memex.semantic.embedder import get_ficha_embedder
from memex.semantic.neighbors import nearest

_log = get_logger("memex.modules.asuntos.gemelos")

PURPOSE = "asuntos_judge"
#: Módulo dueño de los vectores de asuntos en `semantic_vectors` (molde de ficha, modelo de fichas;
#: compartido con `candidatos`).
SEMANTIC_SLUG = SLUG_ASUNTOS
#: Candidatas que llegan al juez por asunto propuesto (acota las llamadas).
MAX_CANDIDATES = 3
#: Piso de coseno con el MODELO DE FICHAS (2026-10-02, sobre los 86 asuntos del dueño): la mediana
#: de todos los pares es 0,32 y el percentil 95, 0,54; el duplicado real que el modelo chico dejó
#: pasar («Rizo»/«Riuzo») da 0,71; dos ediciones del mismo trámite, 0,94 (eso lo decide el juez).
SEMANTIC_MIN_SCORE = 0.60
#: Piso del BARRIDO del curador (todo el catálogo contra todo): más alto que el de creación, porque
#: ahí cada par cuesta una llamada al juez y entre 0,60 y 0,75 casi todo eran trámites distintos
#: de la misma institución o hackathons distintos (medido 2026-10-03: 33 pares, ninguno gemelo).
SWEEP_MIN_SCORE = 0.75
#: Dos tokens distintivos que difieren en UNA letra («rizo» / «riuzo») son el mismo nombre escrito
#: distinto: candidato para el juez, nunca exacto.
_NEAR_TOKEN_MIN_LEN = 4
#: Entidades en común para sospechar (dos nombres propios compartidos: el organizador y el evento).
MIN_SHARED_ENTITIES = 2
MIN_CONFIDENCE = 0.6
_MAX_TOKENS = 300
_TOKEN_RX = re.compile(r"[^\wáéíóúñü]+")
_STOP = frozenset(
    {"de", "del", "la", "el", "los", "las", "y", "en", "a", "para", "por", "con", "the", "of"}
)
#: Largo mínimo de un token para identificar un hilo («bootcamp», no «curso» ni «2026»).
_DISTINCTIVE_TOKEN_LEN = 7


@dataclass(frozen=True)
class TwinCandidate:
    """Un asunto del catálogo que podría ser la misma cosa que el propuesto."""

    asunto: store.Asunto
    reason: str
    score: float = 0.0
    #: Nombre o alias iguales: no hace falta juez.
    exact: bool = False
    #: Orden ante el juez: 2 = entidades en común (nombres propios compartidos), 1 = tokens
    #: distintivos, 0 = parecido por significado. Medido (2026-09-26): el par real compartía tres
    #: entidades y puntuaba 0,81; otro hackathon sin nada en común puntuaba 0,68 y salía primero.
    tier: int = 0


@dataclass(frozen=True)
class Proposed:
    """Lo que el asignador quiere abrir (subconjunto de `assign.NewAsunto`)."""

    ref: str
    name: str
    kind: str
    description: str
    entities: tuple[str, ...]


def proposed_text(p: Proposed) -> str:
    """El asunto PROPUESTO rendido con el molde de ficha (sus entidades como claves): cae en el
    mismo sitio del espacio que los del catálogo (`candidatos.asunto_ficha_text`)."""
    return ficha_text(p.name, p.kind, list(p.entities[:6]), p.description)


def _tokens(name: str) -> frozenset[str]:
    return frozenset(t for t in _TOKEN_RX.split(name.lower()) if t and t not in _STOP)


def _distinctive(tokens: frozenset[str]) -> set[str]:
    return {t for t in tokens if len(t) >= _DISTINCTIVE_TOKEN_LEN and not t.isdigit()}


def _edit_distance_le1(a: str, b: str) -> bool:
    """¿`a` y `b` difieren en UNA letra INTERIOR (cambio, falta o sobra que no sea la última)?

    Al final de la palabra una letra de diferencia casi siempre es gramática, no otro nombre:
    «proyecto»/«proyectos», «cita»/«citas», «paga»/«pago», «avanza»/«avanz» (medido 2026-10-03
    sobre el catálogo del dueño: todos los pares así eran distintos). «rizo»/«riuzo» sí."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diffs = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
        return len(diffs) == 1 and diffs[0] < len(a) - 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = 0
    while i < len(short) and short[i] == long_[i]:
        i += 1
    return i < len(short) and short[i:] == long_[i + 1 :]


def near_tokens(a: frozenset[str], b: frozenset[str]) -> list[tuple[str, str]]:
    """Pares de tokens casi iguales (una letra de diferencia) entre dos nombres, sin los iguales:
    «rizo»/«riuzo», «cometa»/«comeda». Solo tokens de 4+ letras y que no sean números."""
    out: list[tuple[str, str]] = []
    for x in sorted(a):
        if len(x) < _NEAR_TOKEN_MIN_LEN or x.isdigit():
            continue
        for y in sorted(b):
            if (
                y != x
                and len(y) >= _NEAR_TOKEN_MIN_LEN
                and not y.isdigit()
                and _edit_distance_le1(x, y)
            ):
                out.append((x, y))
    return out


def refresh_vectors(conn: Any, user_id: int, catalog: Sequence[store.Asunto]) -> int:
    """Asegura el vector (modelo de fichas) de cada asunto del catálogo (salta los que no
    cambiaron). Cubre todas las vías de creación (asignador, CLI, agente, curador) sin tocarlas.
    Best-effort."""
    try:
        return refresh_asunto_vectors(conn, user_id, catalog)
    except Exception as exc:  # pragma: no cover - defensivo
        _log.warning("asuntos.gemelos.vectors_failed", user_id=user_id, error=str(exc)[:200])
        return 0


def semantic_pairs(
    conn: Any, user_id: int, asuntos: Sequence[store.Asunto], *, floor: float = SWEEP_MIN_SCORE
) -> dict[tuple[int, int], float]:
    """Pares de asuntos (a<b) cuyo parecido por significado (modelo de fichas) alcanza `floor`:
    la vía por la que el curador encuentra duplicados que no comparten ninguna palabra. Sin
    embedder, vacío."""
    emb = get_ficha_embedder()
    if emb is None or len(asuntos) < 2:
        return {}
    refresh_vectors(conn, user_id, asuntos)
    ids = [a.id for a in asuntos]
    out: dict[tuple[int, int], float] = {}
    from memex.semantic.neighbors import vector_of

    for a in asuntos:
        v = vector_of(conn, user_id, SEMANTIC_SLUG, a.id, model=emb.model)
        if v is None:
            continue
        for n in nearest(
            conn,
            user_id,
            slug=SEMANTIC_SLUG,
            query=v,
            model=emb.model,
            k=MAX_CANDIDATES,
            min_score=floor,
            exclude=[a.id],
            scope_ids=ids,
        ):
            key = (min(a.id, n.ref_id), max(a.id, n.ref_id))
            out[key] = max(out.get(key, 0.0), n.score)
    return out


def find_twin_candidates(
    conn: Any, user_id: int, proposed: Proposed, catalog: Sequence[store.Asunto]
) -> list[TwinCandidate]:
    """Asuntos del catálogo que podrían ser la misma cosa que `proposed`, de más a menos seguro:
    nombre/alias igual (exacto, sin juez) → entidades en común → tokens distintivos en común o
    casi iguales (una letra) → vecinos por significado (modelo de fichas). Un `servicio` (pagos
    recurrentes) no se empareja con otra clase. Tope `MAX_CANDIDATES` para el juez."""
    wanted_names = {store.normalize_name(proposed.name)}
    wanted_tokens = _tokens(proposed.name)
    wanted_ents = {e.lower() for e in proposed.entities}
    out: list[TwinCandidate] = []
    seen: set[int] = set()
    for a in catalog:
        if a.merged_into_id is not None:
            continue
        if a.kind != proposed.kind and "servicio" in (a.kind, proposed.kind):
            continue
        names = {store.normalize_name(a.name), *(store.normalize_name(x) for x in a.aliases)}
        if names & wanted_names:
            return [TwinCandidate(a, "mismo nombre/alias", 1.0, exact=True)]
        ents = {e.lower() for e in a.entities}
        shared_ents = ents & wanted_ents
        toks = _tokens(a.name).union(*(_tokens(x) for x in a.aliases))
        shared_toks = _distinctive(toks & wanted_tokens)
        if len(shared_ents) >= MIN_SHARED_ENTITIES:
            out.append(
                TwinCandidate(
                    a,
                    f"entidades en común: {', '.join(sorted(shared_ents)[:3])}",
                    round(len(shared_ents) / max(len(wanted_ents), 1), 3),
                    tier=2,
                )
            )
            seen.add(a.id)
        elif len(shared_toks) >= 2 or (shared_toks and a.status == "candidato"):
            out.append(
                TwinCandidate(
                    a,
                    f"tokens en común: {', '.join(sorted(shared_toks)[:3])}",
                    round(len(shared_toks) / max(len(_distinctive(wanted_tokens)), 1), 3),
                    tier=1,
                )
            )
            seen.add(a.id)
        elif near := near_tokens(wanted_tokens, toks):
            # «Proyecto Riuzo» contra «Proyecto Rizo» (2026-10-03): el chat lo nombraba con una
            # letra de más; ni los tokens ni el modelo chico (0,55) lo acercaron al juez.
            out.append(
                TwinCandidate(
                    a,
                    "nombre casi igual: " + ", ".join(f"{x}~{y}" for x, y in near[:2]),
                    0.9,
                    tier=1,
                )
            )
            seen.add(a.id)
    by_id = {a.id: a for a in catalog}
    scope = [a.id for a in catalog if a.id not in seen and a.merged_into_id is None]
    found: list[Any] = []
    emb = get_ficha_embedder()
    if scope and emb is not None:
        try:
            q = emb.embed([proposed_text(proposed)])[0]
            found = nearest(
                conn,
                user_id,
                slug=SEMANTIC_SLUG,
                query=q,
                model=emb.model,
                k=settings.semantic_top_k,
                min_score=SEMANTIC_MIN_SCORE,
                scope_ids=scope,
            )
        except Exception as exc:  # pragma: no cover - defensivo
            _log.warning("asuntos.gemelos.neighbors_failed", user_id=user_id, error=str(exc)[:200])
            found = []
        for n in found:
            hit = by_id.get(n.ref_id)
            if hit is None or (
                hit.kind != proposed.kind and "servicio" in (hit.kind, proposed.kind)
            ):
                continue
            out.append(TwinCandidate(hit, f"parecido por significado ({n.score:.2f})", n.score))
    out.sort(key=lambda c: (-c.tier, -c.score, c.asunto.id))
    return out[:MAX_CANDIDATES]


# --- juez --------------------------------------------------------------------------------- #

JUDGE_SYSTEM_PROMPT = (
    "Sos un juez de ASUNTOS personales (hilos de la vida de una persona: un evento al que va, un\n"
    "programa que cursa, un trámite, un viaje, un proyecto). Te doy (A) un asunto que YA existe\n"
    "en su catálogo, con su descripción, entidades, fechas y una muestra de sus mensajes, y (B)\n"
    "un asunto que un lector automático propone abrir a partir de mensajes nuevos.\n\n"
    "Decidí si B es LA MISMA COSA DEL MUNDO que A, vista desde otro canal, otro remitente, otro\n"
    "idioma u otro nombre (la confirmación del organizador de algo a lo que la persona ya se\n"
    "postuló; el evento y la beca, el viaje o la postulación PARA ese mismo evento; la misma\n"
    "edición de un programa nombrada por su sigla), o una cosa DISTINTA (otra edición u otra\n"
    "fecha del mismo programa, otro evento del mismo organizador, otro trámite parecido).\n"
    "Pistas: mismas fechas y mismo lugar = misma; fechas o ciudad distintas = distinta; el\n"
    "organizador o la comunidad en común NO alcanza; que uno sea un paso o requisito del otro\n"
    "(la beca para ir al evento) SÍ es la misma cosa: un solo hilo.\n\n"
    'Respondé SOLO con JSON: {"same": true | false, "confidence": 0.0-1.0, '
    '"reason": "<corta>"}.'
)


def render_pair(existing: store.Asunto, sample: Sequence[str], proposed: Proposed) -> str:
    first = existing.first_signal_at.date().isoformat() if existing.first_signal_at else "?"
    last = existing.last_signal_at.date().isoformat() if existing.last_signal_at else "?"
    alias = f" (alias: {', '.join(existing.aliases[:3])})" if existing.aliases else ""
    lines = [
        "(A) Asunto del catálogo:",
        f"  nombre: {existing.name}{alias}",
        f"  tipo: {existing.kind} · estado del ciclo: {existing.status}",
        f"  descripción: {existing.description[:300] or '—'}",
        f"  entidades: {', '.join(existing.entities[:8]) or '—'}",
        f"  señal: {existing.evidence_count} mensajes, {first} → {last}",
        f"  estado vigente: {existing.state_text[:200] or '—'}",
        f"  muestra de mensajes: {'; '.join(sample[:5]) or '—'}",
        "",
        "(B) Asunto propuesto:",
        f"  nombre: {proposed.name}",
        f"  tipo: {proposed.kind}",
        f"  descripción: {proposed.description[:300] or '—'}",
        f"  entidades: {', '.join(proposed.entities[:8]) or '—'}",
    ]
    return "\n".join(lines)


async def judge_same_asunto(
    llm: LLMClient, *, existing: store.Asunto, sample: Sequence[str], proposed: Proposed
) -> tuple[Verdict, LLMResult]:
    msgs = [
        ChatMessage("system", JUDGE_SYSTEM_PROMPT),
        ChatMessage("user", render_pair(existing, sample, proposed)),
    ]
    result = await llm.complete(
        msgs, response_format="json_object", temperature=0.0, max_tokens=_MAX_TOKENS
    )
    return parse_verdict(result.content), result


def _judge_client(user_id: int) -> LLMClient:
    """Cliente del juez (`asuntos_judge`). Módulo-nivel para que los tests lo reemplacen."""
    return build_llm_client(PURPOSE, user_id=user_id)


def _sample(conn: Any, user_id: int, asunto_id: int) -> list[str]:
    ev = store.evidence_of(conn, user_id, asunto_id)
    return [
        f"[{e.occurred_at:%Y-%m-%d}] {e.sender[:30]}: {e.subject[:70]}"
        for e in ev[:5]
        if e.occurred_at
    ]


@dataclass(frozen=True)
class Twin:
    asunto_id: int
    reason: str


async def resolve_twins(
    user_id: int, proposed: Sequence[Proposed], catalog: Sequence[store.Asunto]
) -> dict[str, Twin]:
    """ref (`nuevo:N`) → asunto del catálogo que YA es esa cosa. Regla barata sobre el catálogo
    (con los vectores al día) y juez atómico para la sospecha; nombre/alias igual no pasa por el
    juez. Sin juez disponible (proveedor sin configurar, error) solo valen los exactos: mejor un
    asunto de más que fundir dos hilos distintos sin mirar."""
    if not proposed:
        return {}
    out: dict[str, Twin] = {}
    with connection() as conn:
        refresh_vectors(conn, user_id, catalog)
        cands = {p.ref: find_twin_candidates(conn, user_id, p, catalog) for p in proposed}
        samples = {
            c.asunto.id: _sample(conn, user_id, c.asunto.id)
            for cs in cands.values()
            for c in cs
            if not c.exact
        }
    llm: LLMClient | None = None
    unavailable = False
    try:
        for p in proposed:
            for c in cands.get(p.ref, []):
                if c.exact:
                    out[p.ref] = Twin(c.asunto.id, c.reason)
                    break
                if llm is None and not unavailable:
                    try:
                        llm = _judge_client(user_id)
                    except LLMConfigError as exc:
                        unavailable = True
                        _log.warning(
                            "asuntos.gemelos.judge_unavailable", user_id=user_id, error=str(exc)
                        )
                if llm is None:
                    break
                started = datetime.now()
                try:
                    verdict, result = await judge_same_asunto(
                        llm, existing=c.asunto, sample=samples.get(c.asunto.id, []), proposed=p
                    )
                except LLMDeferError as exc:
                    # El juez (codex) está sin cuota: valen solo los gemelos exactos y la
                    # asignación sigue; el barrido de gemelos vuelve a mirar estos asuntos.
                    unavailable = True
                    await aclose_llm(llm)
                    llm = None
                    _log.warning(
                        "asuntos.gemelos.judge_deferred", user_id=user_id, error=str(exc)[:200]
                    )
                    break
                except LLMQuotaError:
                    raise
                except LLMError as exc:
                    _log.warning(
                        "asuntos.gemelos.judge_error",
                        user_id=user_id,
                        name=p.name[:80],
                        error=str(exc)[:200],
                    )
                    continue
                latency = int((datetime.now() - started).total_seconds() * 1000)
                record_llm_call(
                    user_id=user_id,
                    purpose=PURPOSE,
                    model=result.model,
                    prompt_tokens=result.usage.prompt_tokens,
                    completion_tokens=result.usage.completion_tokens,
                    cache_hit_tokens=result.usage.cache_hit_tokens,
                    cost_usd=result.cost_usd or Decimal("0"),
                    latency_ms=result.latency_ms or latency,
                    status="ok",
                    metadata={
                        "asunto_id": c.asunto.id,
                        "proposed": p.name[:120],
                        "reason": c.reason,
                        "same": verdict.same,
                        "confidence": verdict.confidence,
                    },
                    response_text=result.content[:500] if result.content else None,
                )
                _log.info(
                    "asuntos.gemelos.judged",
                    user_id=user_id,
                    asunto_id=c.asunto.id,
                    proposed=p.name[:80],
                    candidate_reason=c.reason,
                    same=verdict.same,
                    confidence=verdict.confidence,
                    reason=verdict.reason[:120],
                )
                if verdict.same and verdict.confidence >= MIN_CONFIDENCE:
                    out[p.ref] = Twin(c.asunto.id, f"{c.reason}; juez: {verdict.reason[:80]}")
                    break
    finally:
        if llm is not None:
            await aclose_llm(llm)
    return out


def as_proposed(items: Sequence[Any]) -> list[Proposed]:
    """`assign.NewAsunto` → `Proposed` (duck-typed para no importar assign desde acá)."""
    return [
        Proposed(
            ref=str(n.ref),
            name=str(n.name),
            kind=str(n.kind),
            description=str(n.description or ""),
            entities=tuple(str(e) for e in (n.entities or ())),
        )
        for n in items
    ]


def twins_as_ids(twins: Mapping[str, Twin]) -> dict[str, int]:
    return {ref: t.asunto_id for ref, t in twins.items()}
