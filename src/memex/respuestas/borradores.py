"""Dejar el borrador de una respuesta en el correo de la persona, listo para revisar y enviar.

Nunca se envía nada: en Gmail el borrador entra por IMAP a la carpeta de borradores, con las
cabeceras del hilo (In-Reply-To/References) para que aparezca dentro de la conversación; en
Outlook lo crea el cliente local con «Responder» sobre el correo original (`para_outlook` le dice
cuáles faltan y `registrar_outlook` anota el resultado). Cada borrador se deja una sola vez por
cuenta: lo registra `mod_respuestas.borrador_en`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.db import connection
from memex.ingestors.imap.client import ImapClient
from memex.ingestors.imap.config import ImapConfig
from memex.logging import get_logger
from memex.processing.render import QUOTE_OMITTED, strip_quoted_replies
from memex.sources.resolver import build_resolved_env

_log = get_logger("memex.respuestas.borradores")

TZ = ZoneInfo("America/Bogota")
#: Líneas del correo original que van citadas debajo del borrador.
_CITA = 40


def _bracket(mid: str) -> str:
    m = mid.strip()
    return m if m.startswith("<") else f"<{m.strip('<>')}>"


def _destinatario(payload: Mapping[str, Any]) -> tuple[str, str]:
    """(nombre, correo) a quien se responde: Reply-To si lo hay, si no el remitente."""
    for a in payload.get("reply_to") or []:
        if isinstance(a, Mapping) and a.get("email"):
            return str(a.get("name") or ""), str(a["email"])
    frm = payload.get("from")
    if isinstance(frm, Mapping) and frm.get("email"):
        return str(frm.get("name") or ""), str(frm["email"])
    raise ValueError("el correo no tiene a quién responder")


def asunto_de_respuesta(payload: Mapping[str, Any], sugerido: str = "") -> str:
    if sugerido.strip():
        return sugerido.strip()
    original = str(payload.get("subject") or "").strip()
    return original if re.match(r"(?i)\s*re\s*:", original) else f"Re: {original}".strip()


def cita(payload: Mapping[str, Any], recibido: datetime) -> str:
    """«El 19 oct 2026 12:09, Casa Marina <…> escribió:» + el original citado con «> »."""
    nombre, correo = _destinatario(payload)
    quien = f"{nombre} <{correo}>" if nombre else correo
    cuerpo = [
        linea
        for linea in strip_quoted_replies(str(payload.get("body_text") or "")).strip().splitlines()
        if linea.strip() != QUOTE_OMITTED
    ]
    citado = "\n".join(f"> {linea}" for linea in cuerpo[:_CITA])
    cuando = recibido.astimezone(TZ).strftime("%d/%m/%Y %H:%M")
    return f"El {cuando}, {quien} escribió:\n{citado}"


def mime_respuesta(
    payload: Mapping[str, Any],
    *,
    de: str,
    asunto: str,
    cuerpo: str,
    recibido: datetime,
    ahora: datetime | None = None,
) -> bytes:
    """El correo de respuesta completo (RFC 822), con las cabeceras del hilo."""
    nombre, correo = _destinatario(payload)
    msg = EmailMessage()
    msg["From"] = de
    msg["To"] = f'"{nombre}" <{correo}>' if nombre else correo
    msg["Subject"] = asunto_de_respuesta(payload, asunto)
    msg["Date"] = format_datetime(ahora or datetime.now(UTC))
    msg["Message-ID"] = make_msgid(domain=de.split("@")[-1].strip("> ") or None)
    mid = str(payload.get("message_id") or "").strip()
    if mid:
        refs = [_bracket(r) for r in (payload.get("references") or []) if str(r).strip()]
        msg["In-Reply-To"] = _bracket(mid)
        msg["References"] = " ".join([*refs, _bracket(mid)])
    msg.set_content(f"{cuerpo.rstrip()}\n\n{cita(payload, recibido)}\n")
    return bytes(msg)


def _pendientes_sin_borrador(
    conn: Connection, user_id: int, *, tipo: str, cuenta: str, source_id: int | None = None
) -> list[Mapping[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            text(
                """
                SELECT r.id, r.asunto, r.borrador, i.source_id, i.external_id, i.occurred_at,
                       i.payload
                FROM mod_respuestas r
                JOIN inbox i ON i.id = r.inbox_id JOIN sources s ON s.id = i.source_id
                WHERE r.user_id = :u AND r.status = 'pendiente' AND r.canal = 'correo'
                  AND r.borrador <> '' AND s.type = :tipo
                  AND NOT (r.borrador_en ? :cuenta)
                  AND (CAST(:sid AS BIGINT) IS NULL OR i.source_id = :sid)
                ORDER BY r.id
                """
            ),
            {"u": user_id, "tipo": tipo, "cuenta": cuenta, "sid": source_id},
        )
        .mappings()
        .all()
    ]


def _anotar(conn: Connection, rid: int, cuenta: str, dato: dict[str, Any]) -> None:
    conn.execute(
        text(
            "UPDATE mod_respuestas SET borrador_en = borrador_en || "
            "jsonb_build_object(CAST(:k AS TEXT), CAST(:v AS JSONB)), updated_at = NOW() "
            "WHERE id = :id"
        ),
        {"k": cuenta, "v": json.dumps(dato, ensure_ascii=False), "id": rid},
    )


def _imap_config(conn: Connection, user_id: int, source_id: int) -> ImapConfig:
    row = (
        conn.execute(
            text("SELECT config, account_id FROM sources WHERE id = :sid"), {"sid": source_id}
        )
        .mappings()
        .one()
    )
    cfg = dict(row["config"] or {})
    env = build_resolved_env(
        conn,
        user_id=user_id,
        source_type="imap",
        cfg=cfg,
        account_id=int(row["account_id"]) if row["account_id"] is not None else None,
    )
    return ImapConfig.from_source_config(cfg, env=env)


def dejar_en_gmail(user_id: int) -> int:
    """Los borradores de correos llegados por IMAP que aún no están en la cuenta. Un fallo de una
    cuenta (token vencido) no frena las demás; queda para la próxima corrida."""
    with connection() as conn:
        filas = _pendientes_sin_borrador(conn, user_id, tipo="imap", cuenta="gmail")
    por_fuente: dict[int, list[Mapping[str, Any]]] = {}
    for f in filas:
        por_fuente.setdefault(int(f["source_id"]), []).append(f)
    hechos = 0
    for sid, grupo in por_fuente.items():
        try:
            with connection() as conn:
                cfg = _imap_config(conn, user_id, sid)
            with ImapClient(cfg) as client:
                for f in grupo:
                    raw = mime_respuesta(
                        f["payload"],
                        de=cfg.username,
                        asunto=str(f["asunto"]),
                        cuerpo=str(f["borrador"]),
                        recibido=f["occurred_at"],
                    )
                    carpeta = client.append_draft(raw)
                    with connection() as conn:
                        _anotar(
                            conn,
                            int(f["id"]),
                            "gmail",
                            {"carpeta": carpeta, "at": datetime.now(UTC).isoformat()},
                        )
                    hechos += 1
        except Exception as e:  # login/red de esa cuenta
            _log.error(
                "respuestas.gmail_fallido",
                source_id=sid,
                exc_type=type(e).__name__,
                exc_msg=str(e)[:300],
            )
    _log.info("respuestas.gmail", user_id=user_id, borradores=hechos)
    return hechos


def para_outlook(conn: Connection, user_id: int, source_id: int) -> list[dict[str, Any]]:
    """Lo que el cliente local tiene que dejar como borrador en Outlook (de ESA fuente)."""
    out: list[dict[str, Any]] = []
    for f in _pendientes_sin_borrador(
        conn, user_id, tipo="outlook", cuenta="outlook", source_id=source_id
    ):
        out.append(
            {
                "id": int(f["id"]),
                "external_id": str(f["external_id"]),
                "message_id": str(f["payload"].get("message_id") or ""),
                "asunto": asunto_de_respuesta(f["payload"], str(f["asunto"])),
                "cuerpo": str(f["borrador"]),
            }
        )
    return out


def registrar_outlook(
    conn: Connection, user_id: int, rid: int, *, ok: bool, ref: str = "", error: str = ""
) -> bool:
    """Lo que hizo el cliente local con un borrador. Si falló, no se anota: se reintenta."""
    if not ok:
        _log.warning("respuestas.outlook_fallido", id=rid, error=error[:300])
        return False
    existe = conn.execute(
        text("SELECT 1 FROM mod_respuestas WHERE id = :id AND user_id = :u"),
        {"id": rid, "u": user_id},
    ).first()
    if existe is None:
        return False
    _anotar(conn, rid, "outlook", {"ref": ref, "at": datetime.now(UTC).isoformat()})
    return True
