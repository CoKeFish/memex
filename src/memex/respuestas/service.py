"""Mensajes por responder: candidatos, «¿ya respondió?», el juez con borrador y el registro.

Una corrida:
1. junta los mensajes recientes que son PARA la persona (`dirigido`) y que no se evaluaron aún;
   en un chat, solo el último mensaje sin contestar de cada conversación (lo anterior va como
   contexto: una conversación es un turno, no diez llamadas);
2. lo que ya tiene respuesta suya (en Enviados o en el chat) se registra sin llamar al modelo;
3. el resto va al modelo, de a uno, con su hilo: ¿pide respuesta? ¿qué? ¿para cuándo? borrador;
4. revisa las pendientes: si apareció la respuesta, quedan `respondida`.

Cada mensaje evaluado deja su fila (aunque no pida nada): no se vuelve a pagar por él.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.core.observability import record_llm_call
from memex.core.owner import get_profile, owner_block
from memex.core.source import SourceKind
from memex.db import connection
from memex.llm import ChatMessage, LLMClient, aclose_llm, build_llm_client
from memex.llm.client import LLMDeferError
from memex.logging import get_logger
from memex.modules.chat_context import ChatModes, chat_modes_for_source
from memex.processing.render import render_payload
from memex.respuestas.dirigido import (
    FRECUENTE,
    Persona,
    nombres_de_pila,
    via_chat,
    via_correo,
)
from memex.respuestas.prompt import PROMPT
from memex.semantic.neighbors import nearest_to
from memex.sources import kind_for_type

_log = get_logger("memex.respuestas")

CONSUMER = "respuestas"
TZ = ZoneInfo("America/Bogota")

#: Ventana de la primera mirada: lo de hace más de dos semanas ya no se «sugiere» responder.
DIAS = 14
#: Llamadas al modelo por corrida (lo demás queda para la siguiente).
MAX_POR_CORRIDA = 40
#: En un chat lo de hace días ya no se contesta: la ventana es más corta que la del correo.
DIAS_CHAT = 3
#: Un chat recién escrito puede estar en plena conversación: se espera antes de juzgarlo.
ESPERA_CHAT = timedelta(minutes=15)
#: Mensajes de contexto de un chat y de un hilo de correo.
CONTEXTO_CHAT = 12
CONTEXTO_HILO = 6
#: Correos de otros hilos que se parecen (vecinos semánticos): cuántos, desde qué parecido y de
#: cuánto antes del mensaje (lo posterior siempre entra: es lo que puede haber cambiado).
RELACIONADOS = 4
RELACIONADOS_MIN = 0.6
RELACIONADOS_DIAS = timedelta(days=30)
_RELACIONADO = 900
_CUERPO = 3500
_COMO_LLEGO = {
    "copia": "en copia",
    "oculta": "en copia oculta (CCO)",
    "grupo": "en un envío a muchos destinatarios (circular, lista, todos los huéspedes)",
}
#: Motivo de un mensaje cubierto por el último de su turno (y cómo reconocerlo al rehacer).
_CUBIERTO_TXT = "va junto con el mensaje "
_CUBIERTO = re.compile(re.escape(_CUBIERTO_TXT) + r"(\d+)$")
_OCR = 2500


@dataclass
class Candidato:
    inbox_id: int
    canal: str  # correo | chat
    via: str
    source_id: int
    occurred_at: datetime
    payload: dict[str, Any]
    #: En un chat, los mensajes anteriores del mismo turno sin contestar (quedan cubiertos).
    cubre: list[int] = field(default_factory=list)


@dataclass
class Juicio:
    requiere: bool
    motivo: str = ""
    pide: str = ""
    plazo: date | None = None
    urgencia: str = "normal"
    asunto: str = ""
    borrador: str = ""
    faltan: list[str] = field(default_factory=list)


@dataclass
class Stats:
    candidatos: int = 0
    ya_respondidas: int = 0
    juzgadas: int = 0
    pendientes: int = 0
    no_requiere: int = 0
    cerradas: int = 0
    errores: int = 0
    llamadas: int = 0
    costo_usd: float = 0.0


# --- la persona ------------------------------------------------------------------------ #


def cargar_persona(conn: Connection, user_id: int, desde: datetime) -> Persona:
    """Cómo se reconoce a la persona: sus correos (los que firma lo que ella envió, el de cada
    cuenta conectada), sus nombres (perfil del dueño) y sus mensajes en los chats recientes."""
    correos = {
        str(r[0]).strip().lower()
        for r in conn.execute(
            text(
                """
                SELECT DISTINCT payload->'from'->>'email' FROM inbox
                WHERE user_id = :u AND (payload->>'is_self')::boolean
                  AND payload->'from'->>'email' IS NOT NULL
                UNION
                SELECT config->>'account_email' FROM sources
                WHERE user_id = :u AND config->>'account_email' IS NOT NULL
                UNION
                SELECT email FROM users WHERE id = :u
                """
            ),
            {"u": user_id},
        ).all()
        if r[0]
    }
    perfil = get_profile(conn, user_id)
    nombres = frozenset(perfil.names) or nombres_de_pila(
        str(r[0])
        for r in conn.execute(
            text(
                "SELECT DISTINCT payload->'sender'->>'display_name' FROM inbox "
                "WHERE user_id = :u AND (payload->'sender'->>'is_self')::boolean"
            ),
            {"u": user_id},
        ).all()
        if r[0]
    )
    usuarios = frozenset(
        str(r[0]).lower()
        for r in conn.execute(
            text(
                "SELECT DISTINCT payload->'sender'->>'username' FROM inbox "
                "WHERE user_id = :u AND (payload->'sender'->>'is_self')::boolean "
                "AND payload->'sender'->>'username' IS NOT NULL"
            ),
            {"u": user_id},
        ).all()
    )
    propios: dict[str, set[str]] = {}
    for chat_id, mid in conn.execute(
        text(
            "SELECT payload->>'chat_id', payload->>'message_id' FROM inbox "
            "WHERE user_id = :u AND (payload->'sender'->>'is_self')::boolean "
            "AND occurred_at >= :d"
        ),
        {"u": user_id, "d": desde - timedelta(days=30)},
    ).all():
        propios.setdefault(str(chat_id), set()).add(str(mid))
    # Le escriben seguido y ella nunca les escribió: el banco, la EPS, comunicaciones de la
    # facultad. A quien sí le escribió alguna vez (la agencia, el organizador) no se lo excluye.
    escritos = {
        str(r[0]).strip().lower()
        for r in conn.execute(
            text(
                """
                SELECT DISTINCT a->>'email' FROM inbox i,
                     jsonb_array_elements(COALESCE(i.payload->'to', '[]'::jsonb)
                                          || COALESCE(i.payload->'cc', '[]'::jsonb)) a
                WHERE i.user_id = :u AND (i.payload->>'is_self')::boolean
                """
            ),
            {"u": user_id},
        ).all()
        if r[0]
    }
    en_serie = {
        str(r[0]).strip().lower()
        for r in conn.execute(
            text(
                """
                SELECT lower(payload->'from'->>'email') FROM inbox
                WHERE user_id = :u AND occurred_at >= :d AND payload->'from'->>'email' IS NOT NULL
                  AND NOT COALESCE((payload->>'is_self')::boolean, FALSE)
                GROUP BY 1 HAVING count(*) >= :n
                """
            ),
            {"u": user_id, "d": desde - timedelta(days=16), "n": FRECUENTE},
        ).all()
    } - escritos
    return Persona(
        correos=frozenset(correos),
        remitentes_en_serie=frozenset(en_serie),
        nombres=nombres,
        usuarios=usuarios,
        mensajes_propios={k: frozenset(v) for k, v in propios.items()},
    )


# --- candidatos ------------------------------------------------------------------------ #


def candidatos(
    conn: Connection, user_id: int, persona: Persona, *, desde: datetime, ahora: datetime
) -> list[Candidato]:
    """Los mensajes PARA la persona sin evaluar, más recientes primero. Lo que el filtro de
    relevancia descartó no entra («filtrar es no procesar»)."""
    rows = conn.execute(
        text(
            """
            SELECT i.id, i.source_id, s.type, i.occurred_at, i.payload
            FROM inbox i JOIN sources s ON s.id = i.source_id
            WHERE i.user_id = :u AND i.occurred_at >= :d
              AND NOT EXISTS (SELECT 1 FROM mod_respuestas r WHERE r.inbox_id = i.id)
              AND NOT EXISTS (SELECT 1 FROM relevance_verdicts v
                              WHERE v.inbox_id = i.id AND v.verdict = 'not_relevant')
            ORDER BY i.occurred_at
            """
        ),
        {"u": user_id, "d": desde},
    ).all()
    out: list[Candidato] = []
    modos: dict[int, ChatModes] = {}
    desde_chat = max(desde, ahora - timedelta(days=DIAS_CHAT))
    por_chat: dict[tuple[int, str], Candidato] = {}
    en_curso: set[tuple[int, str]] = set()
    por_hilo: dict[str, Candidato] = {}
    hilo_de: dict[str, str] = {}
    for iid, sid, typ, at, payload in rows:
        try:
            kind = kind_for_type(str(typ))
        except KeyError:
            continue
        p = dict(payload)
        if kind is SourceKind.EMAIL:
            via = via_correo(p, persona)
            if via is None:
                continue
            nuevo = Candidato(int(iid), "correo", via, int(sid), at, p)
            hilo = _hilo(p, hilo_de)
            if hilo is None:
                out.append(nuevo)
                continue
            # Un hilo es un turno, como un chat: se juzga el último correo con los anteriores
            # como contexto (el «verifica los nombres» que el mismo hilo ya resolvió no se repite).
            previo = por_hilo.get(hilo)
            if previo is not None:
                nuevo.cubre = [*previo.cubre, previo.inbox_id]
            por_hilo[hilo] = nuevo
        elif kind is SourceKind.CHAT:
            via = via_chat(p, persona)
            if via is None or at < desde_chat:
                continue
            # Un grupo cercano (amigos, equipo: modo `intimo`) la persona lo lee entero: no se le
            # sugiere qué contestar ahí. Sí en los abiertos, donde no lee y la nombran o responden.
            if via != "privado":
                if int(sid) not in modos:
                    modos[int(sid)] = chat_modes_for_source(conn, int(sid))
                if modos[int(sid)].of(p) == "intimo":
                    continue
            clave = (int(sid), str(p.get("chat_id")))
            if ahora - at < ESPERA_CHAT:
                en_curso.add(clave)
                continue
            nuevo = Candidato(int(iid), "chat", via, int(sid), at, p)
            previo = por_chat.get(clave)
            if previo is not None:
                nuevo.cubre = [*previo.cubre, previo.inbox_id]
            por_chat[clave] = nuevo
    # Una conversación con mensajes de hace minutos sigue en curso: se juzga en otra corrida.
    out.extend(c for k, c in por_chat.items() if k not in en_curso)
    out.extend(por_hilo.values())
    out.sort(key=lambda c: c.occurred_at, reverse=True)
    return out


def _hilo(p: Mapping[str, Any], hilo_de: dict[str, str]) -> str | None:
    """La raíz del hilo de un correo: la primera de References, o la del correo al que responde
    (`hilo_de` recuerda la raíz de los ya vistos, en orden de llegada), o él mismo."""
    mid = _bare(p.get("message_id"))
    refs = [r for r in (_bare(x) for x in (p.get("references") or [])) if r]
    irt = _bare(p.get("in_reply_to"))
    raiz = hilo_de.get(irt) if irt else None
    raiz = raiz or (hilo_de.get(refs[0], refs[0]) if refs else None) or irt or mid
    if mid:
        hilo_de[mid] = raiz
    return raiz or None


# --- ¿ya respondió? -------------------------------------------------------------------- #


def _bare(mid: Any) -> str:
    return str(mid or "").strip().strip("<>").strip()


def respuesta_de(conn: Connection, user_id: int, c: Candidato) -> int | None:
    """El mensaje con el que la persona ya respondió, si existe.

    Correo: uno suyo cuyo In-Reply-To o References nombra a este (vale responder más abajo en el
    mismo hilo). Chat: uno suyo que le contesta a este; en un chat privado, cualquiera posterior."""
    p = c.payload
    if c.canal == "correo":
        mid = _bare(p.get("message_id"))
        if not mid:
            return None
        r = conn.execute(
            text(
                """
                SELECT i.id FROM inbox i
                WHERE i.user_id = :u AND (i.payload->>'is_self')::boolean
                  AND i.occurred_at >= :t
                  AND (btrim(i.payload->>'in_reply_to', '<> ') = :mid
                       OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(
                                     COALESCE(i.payload->'references', '[]'::jsonb)) ref
                                  WHERE btrim(ref, '<> ') = :mid))
                ORDER BY i.occurred_at LIMIT 1
                """
            ),
            {"u": user_id, "t": c.occurred_at - timedelta(minutes=5), "mid": mid},
        ).first()
        return int(r[0]) if r else None
    r = conn.execute(
        text(
            """
            SELECT i.id FROM inbox i
            WHERE i.user_id = :u AND i.source_id = :s
              AND i.payload->>'chat_id' = :chat
              AND (i.payload->'sender'->>'is_self')::boolean
              AND i.occurred_at > :t
              AND (:privado OR i.payload->>'reply_to_message_id' = :mid)
            ORDER BY i.occurred_at LIMIT 1
            """
        ),
        {
            "u": user_id,
            "s": c.source_id,
            "chat": str(p.get("chat_id")),
            "t": c.occurred_at,
            "privado": c.via == "privado",
            "mid": str(p.get("message_id")),
        },
    ).first()
    return int(r[0]) if r else None


# --- contexto para el modelo ----------------------------------------------------------- #


def _ocr(conn: Connection, inbox_id: int) -> str:
    partes = [
        f"{nombre}: {re.sub(r'[ \t]+', ' ', str(txt))[:_OCR]}"
        for nombre, txt in conn.execute(
            text(
                "SELECT filename, ocr_text FROM media_assets WHERE inbox_id = :i "
                "AND ocr_text IS NOT NULL AND ocr_text <> '' ORDER BY id"
            ),
            {"i": inbox_id},
        ).all()
    ]
    return "\n".join(partes)


def _fecha(at: datetime) -> str:
    return at.astimezone(TZ).strftime("%Y-%m-%d %H:%M")


def _render(conn: Connection, inbox_id: int, at: datetime, payload: dict[str, Any]) -> str:
    cuerpo = render_payload(payload, _ocr(conn, inbox_id))
    return f"[{_fecha(at)}] {cuerpo[:_CUERPO]}"


def _relacionados(conn: Connection, user_id: int, c: Candidato, del_hilo: set[int]) -> list[str]:
    """Correos recientes de OTROS hilos sobre lo mismo (vecinos semánticos): lo que otro remitente
    dijo después —la estadía que se alargó— para que el borrador corrija lo que no cuadra."""
    cerca = nearest_to(
        conn,
        user_id,
        slug_from="inbox",
        ref_id=c.inbox_id,
        slug_to="inbox",
        k=RELACIONADOS * 2,
        min_score=RELACIONADOS_MIN,
    )
    ids = [n.ref_id for n in cerca if n.ref_id not in del_hilo]
    if not ids:
        return []
    filas = conn.execute(
        text(
            """
            SELECT id, occurred_at, payload FROM inbox
            WHERE user_id = :u AND id = ANY(:ids) AND occurred_at >= :d
            ORDER BY occurred_at
            """
        ),
        {"u": user_id, "ids": ids, "d": c.occurred_at - RELACIONADOS_DIAS},
    ).all()
    # Los más parecidos dentro de la ventana, contados en orden de llegada.
    rango = {i: n for n, i in enumerate(ids)}
    filas = sorted(sorted(filas, key=lambda r: rango[int(r[0])])[:RELACIONADOS], key=lambda r: r[1])
    if not filas:
        return []
    out = ["OTROS CORREOS RECIENTES QUIZÁ SOBRE LO MISMO (otros hilos; pueden no tener relación):"]
    out += [f"[{_fecha(r[1])}] {render_payload(dict(r[2]))[:_RELACIONADO]}" for r in filas]
    return out


def contexto(conn: Connection, user_id: int, c: Candidato) -> str:
    p = c.payload
    if c.canal == "correo":
        refs = [_bare(r) for r in (p.get("references") or [])]
        refs += [_bare(p.get("in_reply_to"))]
        refs = [r for r in dict.fromkeys(refs) if r]
        previos = conn.execute(
            text(
                """
                SELECT id, occurred_at, payload FROM inbox
                WHERE user_id = :u AND id <> :i
                  AND (btrim(payload->>'message_id', '<> ') = ANY(:refs) OR id = ANY(:cubre))
                ORDER BY occurred_at DESC LIMIT :n
                """
            ),
            {"u": user_id, "i": c.inbox_id, "refs": refs, "cubre": c.cubre, "n": CONTEXTO_HILO},
        ).all()
        para = ", ".join(str(a.get("email")) for a in (p.get("to") or []) if isinstance(a, Mapping))
        cc = ", ".join(str(a.get("email")) for a in (p.get("cc") or []) if isinstance(a, Mapping))
        partes = _relacionados(conn, user_id, c, {int(r[0]) for r in previos})
        if previos:
            partes.append("EL HILO, DEL MÁS VIEJO AL MÁS NUEVO:")
        partes += [_render(conn, int(r[0]), r[1], dict(r[2])) for r in reversed(previos)]
        partes.append(
            f"EL MENSAJE A EVALUAR (le llegó {_COMO_LLEGO.get(c.via, 'directo')}; "
            f"Para: {para or '—'}; CC: {cc or '—'}):"
        )
        partes.append(_render(conn, c.inbox_id, c.occurred_at, p))
        return "\n\n".join(partes)
    filas = conn.execute(
        text(
            """
            SELECT id, occurred_at, payload FROM inbox
            WHERE user_id = :u AND source_id = :s AND payload->>'chat_id' = :chat
              AND occurred_at <= :t
            ORDER BY occurred_at DESC LIMIT :n
            """
        ),
        {
            "u": user_id,
            "s": c.source_id,
            "chat": str(p.get("chat_id")),
            "t": c.occurred_at,
            "n": CONTEXTO_CHAT,
        },
    ).all()
    tipo = "chat privado" if c.via == "privado" else f"grupo «{p.get('chat_title') or ''}»"
    como = {
        "privado": "le escriben a él directamente",
        "respuesta": "le responden a un mensaje suyo",
        "mencion": "lo nombran",
    }.get(c.via, "")
    partes = [f"CONVERSACIÓN ({tipo}; {como}). El último mensaje es el que hay que evaluar:"]
    partes += [_render(conn, int(r[0]), r[1], dict(r[2])) for r in reversed(filas)]
    return "\n".join(partes)


def perfil(conn: Connection, user_id: int, persona: Persona) -> tuple[str, str]:
    """(nombre con el que firma, bloque de lo que se sabe de la persona)."""
    prof = get_profile(conn, user_id)
    # Firma con nombre y apellido («Mateo Rivera»), no con el nombre completo de los documentos.
    nombre = next(
        (n for n in prof.names if len(n.split()) == 2),
        prof.names[0] if prof.names else next(iter(sorted(persona.nombres)), "la persona"),
    )
    lineas = [owner_block(prof).strip()]
    if persona.correos:
        lineas.append("- Sus correos: " + ", ".join(sorted(persona.correos)) + ".")
    return nombre, "\n".join(x for x in lineas if x) or "(nada)"


# --- el juez ------------------------------------------------------------------------- #


def parse_juicio(content: str) -> Juicio | None:
    """El JSON del modelo, saneado. Roto o sin la decisión → None (se reintenta otra corrida)."""
    try:
        d = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        m = re.search(r"\{.*\}", content or "", re.S)
        if not m:
            return None
        try:
            d = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    if not isinstance(d, dict) or not isinstance(d.get("requiere_respuesta"), bool):
        return None
    plazo: date | None = None
    raw = d.get("plazo")
    if isinstance(raw, str) and raw.strip():
        try:
            plazo = date.fromisoformat(raw.strip()[:10])
        except ValueError:
            plazo = None
    urg = str(d.get("urgencia") or "normal").strip().lower()
    faltan = d.get("faltan")
    return Juicio(
        requiere=bool(d["requiere_respuesta"]),
        motivo=str(d.get("motivo") or "")[:500],
        pide=str(d.get("pide") or "")[:300],
        plazo=plazo,
        urgencia=urg if urg in ("alta", "normal", "baja") else "normal",
        asunto=str(d.get("asunto") or "")[:300],
        borrador=str(d.get("borrador") or "")[:6000],
        faltan=[str(x)[:120] for x in faltan][:20] if isinstance(faltan, list) else [],
    )


def _guardar(
    conn: Connection,
    user_id: int,
    c: Candidato,
    *,
    status: str,
    juicio: Juicio | None = None,
    respondida_con: int | None = None,
    model: str | None = None,
) -> None:
    j = juicio or Juicio(requiere=False)
    params = {
        "u": user_id,
        "canal": c.canal,
        "via": c.via,
        "status": status,
        "pide": j.pide,
        "plazo": j.plazo,
        "urg": j.urgencia,
        "asunto": j.asunto,
        "borrador": j.borrador,
        "faltan": json.dumps(j.faltan, ensure_ascii=False),
        "motivo": j.motivo,
        "model": model,
        "resp": respondida_con,
    }
    for iid in [c.inbox_id, *c.cubre]:
        cubierto = iid != c.inbox_id
        conn.execute(
            text(
                """
                INSERT INTO mod_respuestas
                  (user_id, inbox_id, canal, via, status, pide, plazo, urgencia, asunto, borrador,
                   faltan, motivo, model, respondida_con, resuelta_at)
                VALUES (:u, :i, :canal, :via, :status, :pide, :plazo, :urg, :asunto, :borrador,
                        CAST(:faltan AS JSONB), :motivo, :model, :resp,
                        CASE WHEN :status = 'pendiente' THEN NULL ELSE NOW() END)
                ON CONFLICT (inbox_id) DO NOTHING
                """
            ),
            {
                **params,
                "i": iid,
                # Lo anterior del mismo turno queda cubierto por el último mensaje: no se repite.
                "status": "no_requiere" if cubierto and status == "pendiente" else status,
                "pide": "" if cubierto else params["pide"],
                "borrador": "" if cubierto else params["borrador"],
                "motivo": f"{_CUBIERTO_TXT}{c.inbox_id}" if cubierto else params["motivo"],
            },
        )
    if c.canal == "chat" and status == "pendiente":
        # Un turno nuevo en el mismo chat reemplaza la sugerencia anterior que seguía abierta.
        conn.execute(
            text(
                """
                UPDATE mod_respuestas r
                SET status = 'descartada', resuelta_at = NOW(), updated_at = NOW(),
                    motivo = 'la conversación siguió: hay un mensaje más nuevo'
                FROM inbox i
                WHERE r.inbox_id = i.id AND r.user_id = :u AND r.status = 'pendiente'
                  AND r.canal = 'chat' AND r.inbox_id <> :i AND i.source_id = :s
                  AND i.payload->>'chat_id' = :chat
                """
            ),
            {
                "u": user_id,
                "i": c.inbox_id,
                "s": c.source_id,
                "chat": str(c.payload.get("chat_id")),
            },
        )


async def juzgar(
    llm: LLMClient, *, nombre: str, perfil_txt: str, ctx: str, hoy: date
) -> tuple[Juicio | None, Any]:
    prompt = PROMPT.format(nombre=nombre, perfil=perfil_txt, hoy=hoy.isoformat(), contexto=ctx)
    result = await llm.complete(
        [ChatMessage("user", prompt)], response_format="json_object", temperature=0.2
    )
    return parse_juicio(result.content), result


def olvidar_juicios(conn: Connection, user_id: int, desde: datetime) -> int:
    """Borra lo que el modelo decidió sobre los mensajes desde `desde`, para volver a juzgarlos
    (tras cambiar el prompt o el armado del contexto). No toca lo que la persona marcó, lo ya
    respondido ni los borradores que ya quedaron en Gmail u Outlook. Un mensaje cubierto por otro
    («va junto con el mensaje N») se olvida solo si N también se olvida: si no, volvería suelto."""
    filas = conn.execute(
        text(
            """
            SELECT r.id, r.inbox_id, r.motivo,
                   r.status IN ('pendiente', 'no_requiere')
                   AND COALESCE(r.borrador_en, '{}'::jsonb) = '{}'::jsonb AS olvidable
            FROM mod_respuestas r JOIN inbox i ON i.id = r.inbox_id
            WHERE r.user_id = :u AND i.occurred_at >= :d
            """
        ),
        {"u": user_id, "d": desde},
    ).all()
    olvidables = {int(f[1]) for f in filas if f[3]}
    ids = []
    for rid, _iid, motivo, olvidable in filas:
        m = _CUBIERTO.match(str(motivo or ""))
        if olvidable and (m is None or int(m.group(1)) in olvidables):
            ids.append(int(rid))
    if not ids:
        return 0
    conn.execute(text("DELETE FROM mod_respuestas WHERE id = ANY(:ids)"), {"ids": ids})
    return len(ids)


def cerrar_respondidas(conn: Connection, user_id: int) -> int:
    """Las pendientes que ya tienen respuesta de la persona pasan a `respondida`."""
    filas = conn.execute(
        text(
            """
            SELECT r.id, r.inbox_id, r.canal, r.via, i.source_id, i.occurred_at, i.payload
            FROM mod_respuestas r JOIN inbox i ON i.id = r.inbox_id
            WHERE r.user_id = :u AND r.status = 'pendiente'
            """
        ),
        {"u": user_id},
    ).all()
    n = 0
    for rid, iid, canal, via, sid, at, payload in filas:
        c = Candidato(int(iid), str(canal), str(via), int(sid), at, dict(payload))
        resp = respuesta_de(conn, user_id, c)
        if resp is None:
            continue
        conn.execute(
            text(
                "UPDATE mod_respuestas SET status = 'respondida', respondida_con = :r, "
                "resuelta_at = NOW(), updated_at = NOW() WHERE id = :id"
            ),
            {"r": resp, "id": rid},
        )
        n += 1
    return n


async def run(
    user_id: int = 1,
    *,
    client: LLMClient | None = None,
    dias: int = DIAS,
    limite: int = MAX_POR_CORRIDA,
    seco: bool = False,
    rehacer: bool = False,
    ahora: datetime | None = None,
) -> Stats:
    """Una corrida (ver el docstring del módulo). `seco`: solo cuenta candidatos, sin modelo ni
    escrituras. `rehacer`: vuelve a juzgar lo de la ventana (ver `olvidar_juicios`)."""
    stats = Stats()
    now = ahora or datetime.now(UTC)
    desde = now - timedelta(days=dias)
    with connection() as conn:
        if rehacer and not seco:
            n = olvidar_juicios(conn, user_id, desde)
            _log.info("respuestas.rehacer", user_id=user_id, olvidados=n)
        persona = cargar_persona(conn, user_id, desde)
        cands = candidatos(conn, user_id, persona, desde=desde, ahora=now)
        stats.candidatos = len(cands)
        nombre, perfil_txt = perfil(conn, user_id, persona)
        if not seco:
            stats.cerradas = cerrar_respondidas(conn, user_id)
    if seco:
        return stats

    owns = client is None
    llm: LLMClient | None = client
    hoy = now.astimezone(TZ).date()
    try:
        for c in cands:
            with connection() as conn:
                resp = respuesta_de(conn, user_id, c)
                if resp is not None:
                    _guardar(
                        conn,
                        user_id,
                        c,
                        status="respondida",
                        respondida_con=resp,
                        juicio=Juicio(requiere=True, motivo="ya respondida"),
                    )
                    stats.ya_respondidas += 1
                    continue
                ctx = contexto(conn, user_id, c)
            if stats.llamadas >= limite:
                break
            if llm is None:
                llm = build_llm_client(CONSUMER, user_id=user_id)
            try:
                juicio, result = await juzgar(
                    llm, nombre=nombre, perfil_txt=perfil_txt, ctx=ctx, hoy=hoy
                )
            except LLMDeferError:
                _log.warning("respuestas.sin_cuota", user_id=user_id)
                break
            except Exception as e:  # un mensaje fallido no frena los demás
                stats.errores += 1
                _log.error(
                    "respuestas.juez_fallido",
                    inbox_id=c.inbox_id,
                    exc_type=type(e).__name__,
                    exc_msg=str(e)[:300],
                )
                continue
            stats.llamadas += 1
            stats.costo_usd += float(result.cost_usd)
            record_llm_call(
                user_id=user_id,
                purpose=CONSUMER,
                model=result.model,
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                cache_hit_tokens=result.usage.cache_hit_tokens,
                cost_usd=result.cost_usd,
                latency_ms=result.latency_ms,
                status="ok" if juicio is not None else "error",
                inbox_id=c.inbox_id,
                source_id=c.source_id,
                error_message=None if juicio is not None else "respuesta sin JSON válido",
                metadata={
                    "via": c.via,
                    "requiere": juicio.requiere if juicio else None,
                    "cubre": c.cubre,
                },
                response_text=result.content,
            )
            if juicio is None:
                stats.errores += 1
                continue
            stats.juzgadas += 1
            with connection() as conn:
                _guardar(
                    conn,
                    user_id,
                    c,
                    status="pendiente" if juicio.requiere else "no_requiere",
                    juicio=juicio,
                    model=result.model,
                )
            if juicio.requiere:
                stats.pendientes += 1
            else:
                stats.no_requiere += 1
    finally:
        if owns and llm is not None:
            await aclose_llm(llm)
    _log.info("respuestas.run", user_id=user_id, **stats.__dict__)
    return stats


def pendientes(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    """Lo que la app muestra: las pendientes con quién, por dónde y el borrador."""
    rows = (
        conn.execute(
            text(
                """
                SELECT r.id, r.inbox_id, r.canal, r.via, r.pide, r.plazo, r.urgencia, r.asunto,
                       r.borrador, r.faltan, r.borrador_en, r.created_at, i.occurred_at,
                       s.type AS source_type, i.payload
                FROM mod_respuestas r
                JOIN inbox i ON i.id = r.inbox_id JOIN sources s ON s.id = i.source_id
                WHERE r.user_id = :u AND r.status = 'pendiente'
                ORDER BY (r.urgencia = 'alta') DESC, r.plazo NULLS LAST, i.occurred_at DESC
                """
            ),
            {"u": user_id},
        )
        .mappings()
        .all()
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        p = r["payload"] or {}
        frm = p.get("from") if isinstance(p.get("from"), Mapping) else None
        snd = p.get("sender") if isinstance(p.get("sender"), Mapping) else None
        de = (
            str(frm.get("name") or frm.get("email") or "")
            if frm
            else str((snd or {}).get("display_name") or "")
        )
        out.append(
            {
                "id": int(r["id"]),
                "inbox_id": int(r["inbox_id"]),
                "canal": r["canal"],
                "via": r["via"],
                "de": de,
                "correo": str(frm.get("email") or "") if frm else None,
                "donde": str(p.get("subject") or p.get("chat_title") or ""),
                "fuente": r["source_type"],
                "recibido": r["occurred_at"],
                "pide": r["pide"],
                "plazo": r["plazo"],
                "urgencia": r["urgencia"],
                "asunto": r["asunto"],
                "borrador": r["borrador"],
                "faltan": list(r["faltan"] or []),
                "borrador_en": dict(r["borrador_en"] or {}),
            }
        )
    return out


ESTADOS_MANUALES = ("respondida", "descartada", "pendiente")


def marcar(conn: Connection, user_id: int, rid: int, status: str) -> bool:
    """«Ya respondí», «No hace falta» o reabrir, desde la app."""
    if status not in ESTADOS_MANUALES:
        raise ValueError(f"estado inválido: {status}")
    r = conn.execute(
        text(
            """
            UPDATE mod_respuestas SET status = :s, updated_at = NOW(),
                   resuelta_at = CASE WHEN :s = 'pendiente' THEN NULL ELSE NOW() END,
                   motivo = CASE WHEN :s = 'descartada' THEN 'la persona dijo que no hace falta'
                                 ELSE motivo END
            WHERE id = :id AND user_id = :u
            """
        ),
        {"s": status, "id": rid, "u": user_id},
    )
    return bool(r.rowcount)
