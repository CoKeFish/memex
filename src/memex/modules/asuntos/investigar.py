"""Investigación: completar los DATOS de un asunto con lo que dice la web oficial.

Un asunto sabe lo que trajeron los mensajes («el ciclo C1-2 empieza el 29», «salón 101»), pero no lo
que nadie escribió porque se da por sabido: la dirección de la sede, el correo y el teléfono de
contacto, el horario de atención, el portal de estudiantes. Esto lo busca en la web y lo deja como
datos del asunto (`mod_asuntos.metadata.datos`, `origin='investigacion'`), cada uno con su fuente.

Reglas, en orden de importancia:

1. **Fuente oficial o no va.** La página de la institución, la empresa o la entidad (su dominio, el
   de los correos que llegaron, sus redes oficiales). Directorios, agregadores, foros y blogs no
   sirven. Cada dato lleva la URL donde se leyó y la frase que lo dice.
2. **Nada de personas.** Se investiga la INSTITUCIÓN, nunca a un individuo: ni profesores, ni
   contactos personales, ni perfiles (regla del dueño). Un correo institucional («info@…»,
   «servicioalcliente@…») sí; el correo personal de alguien, no.
3. **Lo que ya hay no se toca.** Los datos existentes van en el prompt para no repetirlos; un dato
   con el mismo valor no se duplica (`datos.add_dato` deduplica por valor) y nada se borra.
4. **Apagado por defecto.** No hay job: corre a pedido (`memex-asuntos investigar`, la API) y por
   defecto solo PROPONE (`dry_run`); guardar exige `--aplicar`.

Mismo motor que el plan (`planner.py`): `codex exec` con `web_search_mode=live` y `--output-schema`.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import text

from memex.core.observability import record_llm_call
from memex.db import connection
from memex.logging import get_logger
from memex.modules.asuntos import datos as asuntos_datos
from memex.modules.asuntos import store
from memex.modules.asuntos.planner import _binary
from memex.webcontext._codex_subprocess import CodexRun, run_codex

_log = get_logger("memex.modules.asuntos.investigar")

PURPOSE = "asuntos_investigar"
ORIGIN = "investigacion"
_DEFAULT_TIMEOUT_S = 900.0
MAX_HECHOS = 15
#: Por debajo de esto un hallazgo se muestra pero no se guarda aunque se pida aplicar.
MIN_CONFIANZA = 0.7
#: Qué buscar si el pedido no dice otra cosa.
QUE_BUSCAR = (
    "dirección de la sede o del lugar relevante para la persona (y cómo se llama esa sede)",
    "correo(s) de contacto institucionales",
    "teléfono(s) o WhatsApp de atención",
    "sitio web oficial y el portal o plataforma que use la persona (estudiantes, pacientes,"
    " clientes)",
    "horario de atención",
)


@dataclass(frozen=True)
class Hecho:
    etiqueta: str
    valor: str
    fuente: str
    cita: str
    confianza: float


@dataclass(frozen=True)
class Investigacion:
    entidad: str = ""
    sitio_oficial: str = ""
    hechos: tuple[Hecho, ...] = ()
    sin_confirmar: tuple[str, ...] = ()


@dataclass
class ResultadoInvestigacion:
    asunto_id: int
    investigacion: Investigacion
    dry_run: bool
    guardados: list[Hecho] = field(default_factory=list)
    repetidos: list[Hecho] = field(default_factory=list)
    descartados: list[tuple[Hecho, str]] = field(default_factory=list)


def _schema() -> dict[str, Any]:
    """JSON estricto (codex exige `required` = todas las propiedades y sin defaults)."""
    hecho = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "etiqueta": {"type": "string"},
            "valor": {"type": "string"},
            "fuente": {"type": "string"},
            "cita": {"type": "string"},
            "confianza": {"type": "number"},
        },
        "required": ["etiqueta", "valor", "fuente", "cita", "confianza"],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "entidad": {"type": "string"},
            "sitio_oficial": {"type": "string"},
            "hechos": {"type": "array", "items": hecho},
            "sin_confirmar": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["entidad", "sitio_oficial", "hechos", "sin_confirmar"],
    }


def build_prompt(
    *,
    nombre: str,
    tipo: str,
    descripcion: str,
    estado: str,
    entidades: Sequence[str],
    dominios: Sequence[str],
    asuntos_correos: Sequence[str],
    datos: Sequence[tuple[str, str]],
    pedido: str,
    ciudad: str,
) -> str:
    def lista(titulo: str, xs: Sequence[str]) -> str:
        return f"{titulo}:\n" + "".join(f"- {x}\n" for x in xs) if xs else ""

    ya = "".join(f"- {etiqueta}: {valor}\n" for etiqueta, valor in datos)
    que = pedido.strip() or "\n".join(f"- {q}" for q in QUE_BUSCAR)
    return (
        "Investigá en la web para completar los datos prácticos de un asunto de una persona.\n\n"
        f"Asunto: {nombre} (tipo: {tipo})\n"
        + (f"Descripción: {descripcion}\n" if descripcion.strip() else "")
        + (f"Estado actual: {estado}\n" if estado.strip() else "")
        + f"Ciudad de la persona: {ciudad}\n"
        + lista("Entidades mencionadas en sus mensajes", entidades)
        + lista(
            "Dominios de los correos que recibió sobre esto (pistas del sitio oficial)", dominios
        )
        + lista("Asuntos de algunos de esos correos", asuntos_correos)
        + (f"Datos que YA tiene (no los repitas):\n{ya}" if ya else "")
        + f"\nQué buscar:\n{que}\n\n"
        "REGLAS QUE MANDAN:\n"
        "1. SOLO fuentes OFICIALES: el sitio de la institución o empresa (preferí el dominio de "
        "sus correos), sus redes oficiales o el registro público que corresponda. Directorios, "
        "agregadores, mapas de terceros, foros y blogs NO sirven ni para confirmar. Lo que solo "
        "aparezca ahí va en `sin_confirmar`.\n"
        "2. NADA sobre personas individuales: no busques ni devuelvas datos de profesores, "
        "empleados ni de la persona. Solo datos de la INSTITUCIÓN (correos institucionales sí; "
        "correos o teléfonos personales de alguien, no).\n"
        "3. Cada hecho: `etiqueta` corta en español («Dirección sede Centro», «Correo de "
        "atención», «Horario»), `valor` exacto tal como lo publica la fuente, `fuente` = la URL "
        "donde lo leíste, `cita` = la frase de la página que lo dice (máximo 200 caracteres), "
        "`confianza` 0-1 (1 = la página oficial lo dice textual).\n"
        "4. Si hay varias sedes, devolvé la que corresponda a la persona según sus mensajes "
        "(nombre de la sede, ciudad) y decí cuál es en la etiqueta. No listes todas.\n"
        "5. No inventes: si algo no aparece en fuente oficial, no va en `hechos`.\n"
        f"6. Como mucho {MAX_HECHOS} hechos, los más útiles para la persona primero.\n"
    )


def parse_investigacion(raw: str) -> Investigacion:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        _log.warning("asuntos.investigar.json_invalido", chars=len(raw))
        return Investigacion()
    if not isinstance(data, dict):
        return Investigacion()
    hechos: list[Hecho] = []
    for h in data.get("hechos") or []:
        if not isinstance(h, dict):
            continue
        valor = " ".join(str(h.get("valor") or "").split())
        etiqueta = " ".join(str(h.get("etiqueta") or "").split())
        if not valor or not etiqueta:
            continue
        try:
            conf = max(0.0, min(1.0, float(h.get("confianza") or 0)))
        except (TypeError, ValueError):
            conf = 0.0
        hechos.append(
            Hecho(
                etiqueta=etiqueta[:80],
                valor=valor[:300],
                fuente=str(h.get("fuente") or "").strip()[:500],
                cita=" ".join(str(h.get("cita") or "").split())[:200],
                confianza=conf,
            )
        )
        if len(hechos) >= MAX_HECHOS:
            break
    return Investigacion(
        entidad=str(data.get("entidad") or "").strip()[:200],
        sitio_oficial=str(data.get("sitio_oficial") or "").strip()[:300],
        hechos=tuple(hechos),
        sin_confirmar=tuple(
            str(x).strip()[:300] for x in (data.get("sin_confirmar") or []) if str(x).strip()
        )[:10],
    )


def _contexto(conn: Any, user_id: int, asunto_id: int) -> tuple[list[str], list[str]]:
    """Dominios de los remitentes y asuntos de los correos del asunto (pistas del sitio oficial)."""
    rows = conn.execute(
        text(
            """
            SELECT i.payload->'from'->>'email' AS email, i.payload->>'subject' AS subject
            FROM mod_asuntos_evidence e JOIN inbox i ON i.id = e.inbox_id
            WHERE e.user_id = :u AND e.asunto_id = :a AND e.status <> 'rejected'
            ORDER BY i.occurred_at DESC LIMIT 25
            """
        ),
        {"u": user_id, "a": asunto_id},
    ).all()
    genericos = {"gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "icloud.com", "live.com"}
    dominios: list[str] = []
    asuntos: list[str] = []
    for email, subject in rows:
        if email and "@" in email:
            dom = email.rsplit("@", 1)[1].lower()
            if dom not in genericos and dom not in dominios:
                dominios.append(dom)
        if subject and subject.strip() and subject.strip() not in asuntos:
            asuntos.append(" ".join(subject.split())[:120])
    return dominios[:6], asuntos[:8]


async def _ask_codex(prompt: str, *, binary: Sequence[str], timeout_s: float) -> CodexRun:
    sandbox = os.environ.get("MEMEX_CODEX_SANDBOX", "read-only")
    with tempfile.TemporaryDirectory(prefix="memex-asuntos-investigar-") as tmp:
        schema_file = Path(tmp) / "schema.json"
        schema_file.write_text(json.dumps(_schema()), encoding="utf-8")
        extra = ["-c", "web_search_mode=live", "--output-schema", str(schema_file)]
        return await run_codex(
            binary, prompt, extra_args=extra, sandbox=sandbox, timeout_s=timeout_s
        )


def aplicar(
    conn: Any, user_id: int, asunto_id: int, inv: Investigacion, res: ResultadoInvestigacion
) -> None:
    """Guarda los hechos con confianza suficiente y fuente; deja constancia de lo descartado."""
    for h in inv.hechos:
        if h.confianza < MIN_CONFIANZA:
            res.descartados.append((h, f"confianza {h.confianza:.2f} < {MIN_CONFIANZA}"))
            continue
        if not h.fuente.startswith("http"):
            res.descartados.append((h, "sin URL de fuente"))
            continue
        evidencia = f"{h.cita} — {h.fuente}" if h.cita else h.fuente
        try:
            nuevo = asuntos_datos.add_dato(
                conn,
                user_id,
                asunto_id,
                label=h.etiqueta,
                value=h.valor,
                evidence=evidencia,
                origin=ORIGIN,
            )
        except asuntos_datos.SecretDatoError:
            res.descartados.append((h, "parece una credencial"))
            continue
        (res.guardados if nuevo else res.repetidos).append(h)


async def investigar_asunto(
    user_id: int,
    asunto_id: int,
    *,
    pedido: str = "",
    ciudad: str = "Bogotá, Colombia",
    aplicar_cambios: bool = False,
    binary: Sequence[str] | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    ask: Any | None = None,
) -> ResultadoInvestigacion:
    """Investiga el asunto en la web oficial. Por defecto solo propone (`aplicar_cambios=False`).
    `ask` reemplaza a codex (tests)."""
    with connection() as conn:
        a = store.get_asunto(conn, user_id, asunto_id)
        if a is None:
            raise ValueError(f"asunto {asunto_id} no existe")
        datos = [
            (str(d.get("label", "")), str(d.get("value", "")))
            for d in asuntos_datos.datos_of(conn, user_id, asunto_id)
        ]
        dominios, asuntos_correos = _contexto(conn, user_id, asunto_id)
    prompt = build_prompt(
        nombre=a.name,
        tipo=a.kind,
        descripcion=a.description,
        estado=a.state_text,
        entidades=list(a.entities)[:12],
        dominios=dominios,
        asuntos_correos=asuntos_correos,
        datos=datos,
        pedido=pedido,
        ciudad=ciudad,
    )
    if ask is not None:
        raw, usage, latency = await ask(prompt), None, 0
    else:
        run = await _ask_codex(prompt, binary=_binary(binary), timeout_s=timeout_s)
        raw, usage, latency = run.last_message, run.usage, run.latency_ms
    inv = parse_investigacion(raw)
    if usage is not None:
        record_llm_call(
            user_id=user_id,
            purpose=PURPOSE,
            model="codex/default",
            prompt_tokens=usage.input_tokens,
            completion_tokens=usage.output_tokens,
            cache_hit_tokens=usage.cached_input_tokens,
            cost_usd=Decimal("0"),  # codex: suscripción, no se cobra por token
            latency_ms=latency,
            status="ok",
            metadata={"asunto_id": asunto_id, "hechos": len(inv.hechos)},
        )
    res = ResultadoInvestigacion(
        asunto_id=asunto_id, investigacion=inv, dry_run=not aplicar_cambios
    )
    if aplicar_cambios:
        with connection() as conn:
            aplicar(conn, user_id, asunto_id, inv, res)
    _log.info(
        "asuntos.investigar.listo",
        asunto_id=asunto_id,
        hechos=len(inv.hechos),
        guardados=len(res.guardados),
        repetidos=len(res.repetidos),
        descartados=len(res.descartados),
        dry_run=res.dry_run,
    )
    return res


__all__ = [
    "MIN_CONFIANZA",
    "ORIGIN",
    "PURPOSE",
    "Hecho",
    "Investigacion",
    "ResultadoInvestigacion",
    "aplicar",
    "build_prompt",
    "investigar_asunto",
    "parse_investigacion",
]
