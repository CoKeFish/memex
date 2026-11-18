"""El curador: UNA llamada por lote. Ve todas las fichas sospechosas juntas, puede inspeccionar los
mensajes de origen y lo que hay alrededor (`ver.py`, solo lectura) y devuelve los grupos que son
la MISMA cosa de la vida real. Lo que no agrupa queda aparte (sesgo a coexistir: un «distintos»
de más deja dos copias, recuperable; un «el mismo» de más pierde uno).

Si el proveedor no ejecuta comandos (el fallback a DeepSeek), decide con las fichas que tiene.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from memex.llm import ChatMessage, LLMClient, LLMResult

#: Cómo se llaman las herramientas dentro del contenedor.
_HERRAMIENTA = "/app/.venv/bin/python -m memex.curaduria.ver"


@dataclass(frozen=True)
class Ficha:
    id: int
    texto: str


@dataclass(frozen=True)
class Grupo:
    ids: tuple[int, ...]
    motivo: str
    confianza: float


def armar_prompt(dominio: str, criterios: str, fichas: Sequence[Ficha]) -> str:
    """El pedido completo del lote (system + datos en un solo texto: codex recibe texto plano)."""
    que = "eventos de calendario" if dominio == "calendario" else "movimientos de plata"
    lista = "\n".join(f"- [{f.id}] {f.texto}" for f in fichas)
    return f"""Sos el curador de duplicados de memex, el sistema personal de su dueño. Te paso un
LOTE de {que} que un filtro barato marcó como sospechosos de repetirse: el mismo hecho real
reportado por varias fuentes (varios correos de la misma reserva, el correo y Google Calendar, la
alerta del banco y el recibo del comercio). Tu trabajo: decidir qué fichas son la MISMA cosa.

Cómo trabajar:
- Mirá el lote entero: las copias suelen venir en racimos (una reserva que cambió de versión, un
  aviso repetido). Agrupá todas las copias de lo mismo en UN grupo.
- Si una ficha no alcanza para decidir, inspeccioná (SOLO LECTURA; nunca ejecutes otra cosa que
  estos comandos, nunca escribas ni borres nada):
    {_HERRAMIENTA} mensaje <id_mensaje>   → el correo/chat de origen (y el texto de sus adjuntos)
    {_HERRAMIENTA} eventos --desde AAAA-MM-DD [--hasta AAAA-MM-DD] [--texto T]
    {_HERRAMIENTA} gastos --desde AAAA-MM-DD [--hasta AAAA-MM-DD] [--texto T] [--monto N]
  Usalos con criterio: solo cuando la duda es real; no hace falta abrir todo.
- Ante la duda, NO juntes. Dos cosas parecidas pero distintas (dos clases distintas el mismo día,
  un cobro y su devolución, un intento fallido y el cobro que sí pasó) van separadas.

Criterios del dominio (escritos para comparar dos; valen igual dentro de un grupo):
{criterios}

Fichas del lote (el número entre corchetes es el id que tenés que devolver):
{lista}

Respondé SOLO con un objeto JSON:
{{"grupos": [{{"ids": [<id>, <id>, ...], "motivo": "<por qué son lo mismo, corto>",
  "confianza": <0..1>}}]}}
Cada grupo con DOS o más ids que son la misma cosa. Lo que no está en ningún grupo queda aparte.
Un id va en un solo grupo. Si nada se repite: {{"grupos": []}}."""


def parse_grupos(content: str, validos: set[int]) -> list[Grupo]:
    """Los grupos del curador, saneados: solo ids del lote, cada id en un grupo, ≥ 2 por grupo."""
    s = content.strip()
    if s.startswith("```"):
        s = s.strip("`")
        s = s[s.find("{") :]
    inicio, fin = s.find("{"), s.rfind("}")
    try:
        data = json.loads(s[inicio : fin + 1]) if inicio >= 0 and fin > inicio else {}
    except json.JSONDecodeError:
        return []  # respuesta rota: nada se junta (sesgo a coexistir)
    if not isinstance(data, dict):
        return []
    usados: set[int] = set()
    out: list[Grupo] = []
    for g in data.get("grupos") or []:
        if not isinstance(g, dict):
            continue
        ids: list[int] = []
        for x in g.get("ids") or []:
            try:
                i = int(x)
            except (TypeError, ValueError):
                continue
            if i in validos and i not in usados and i not in ids:
                ids.append(i)
        if len(ids) < 2:
            continue
        usados.update(ids)
        try:
            conf = float(g.get("confianza", 0.8))
        except (TypeError, ValueError):
            conf = 0.8
        out.append(Grupo(tuple(ids), str(g.get("motivo") or "")[:500], max(0.0, min(conf, 1.0))))
    return out


async def curar(
    llm: LLMClient, *, dominio: str, criterios: str, fichas: Sequence[Ficha]
) -> tuple[list[Grupo], LLMResult]:
    prompt = armar_prompt(dominio, criterios, fichas)
    result = await llm.complete(
        [ChatMessage("user", prompt)], response_format="json_object", temperature=0.0
    )
    return parse_grupos(result.content, {f.id for f in fichas}), result
