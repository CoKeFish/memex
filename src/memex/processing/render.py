"""Render de un `inbox.payload` a texto plano, agnóstico de la fuente.

Calca el helper del spike: prueba claves comunes de email / telegram / social. Compartido por
relations/summary.py y los módulos de extracción — ambos arman su prompt con el contenido ORIGINAL
(nunca un resumen previo; ADR-015 §9), así que renderizan idéntico.

`ocr_text` es el texto OCR-eado de las imágenes del mensaje (etapa `memex-ocr`). Se inyecta
junto al body para que relations/summary.py y módulos lo vean igual que `body_text`/`subject` —
así datos que solo viven en imágenes (recibos/flyers) llegan al LLM. NO se muta `inbox.payload`
(es el original inmutable); el texto viaja por separado en `WorkRow.ocr_text` y se pasa acá.

Los adjuntos DECLARADOS (`payload.attachments`) se renderizan como un manifest de una línea
(`[Adjuntos: nombre (tamaño), …]`): aunque el adjunto no se haya almacenado/OCR-eado (tipo fuera
de la whitelist, `extract_media` apagado), el LLM al menos sabe QUÉ se adjuntó — sin esto, un
correo cuyo contenido real es el adjunto resume vacío. Este módulo tiene un port TS
(`frontend/src/lib/render-payload.ts`, vista "Input al LLM"): cualquier cambio acá debe
replicarse allá; la paridad se fija con vectores de test idénticos en ambos lados.
"""

from __future__ import annotations

import re
from typing import Any

#: Dónde empieza lo CITADO de un correo anterior (una línea entera): el separador de Outlook
#: antes del encabezado citado, «-----Mensaje original-----» / «Forwarded message», o la línea
#: «El <fecha>, <quien> escribió:» / «On <date> <who> wrote:». Mismo juego de patrones en el
#: port TS (`stripQuotedReplies`).
_QUOTE_CUT = re.compile(
    r"^(?:_{5,}\s*|-{2,}\s*(?:original message|mensaje original|forwarded message|"
    r"mensaje reenviado)\s*-{2,}\s*|(?:on|el)\s.{3,160}?(?:wrote|escribi[oó]):\s*)$",
    re.IGNORECASE,
)
_QUOTE_HEADER_FROM = re.compile(r"^(?:from|de|von)\s*:\s.+$", re.IGNORECASE)
_QUOTE_HEADER_NEXT = re.compile(
    r"^(?:sent|enviado(?: el)?|date|fecha|to|para|subject|asunto)\s*:", re.IGNORECASE
)
#: Si lo que queda antes del corte es más corto que esto, el mensaje ERA la cita (un reenvío
#: con «FYI» arriba): no se recorta nada.
_QUOTE_MIN_KEEP = 40
QUOTE_OMITTED = "[…correos anteriores del hilo omitidos]"


def strip_quoted_replies(body: str) -> str:
    """Corta la cola de un correo donde empieza la CITA de los mensajes anteriores del hilo.

    Lo citado ya se procesó cuando llegó (o lo escribió la propia persona): dejarlo hacía que una
    respuesta de dos líneas volviera a extraer el itinerario viejo que venía citado abajo
    (2026-10-14). Determinista y conservador: corta solo en marcadores de encabezado citado, nunca
    en líneas con «>» (un chat o una lista pueden empezar así), y no corta si lo que queda es casi
    nada (un reenvío cuyo contenido ES la cita)."""
    lines = body.split("\n")
    cut: int | None = None
    for i, raw in enumerate(lines):
        line = raw.strip()
        if _QUOTE_CUT.match(line):
            cut = i
            break
        if _QUOTE_HEADER_FROM.match(line) and any(
            _QUOTE_HEADER_NEXT.match(nxt.strip()) for nxt in lines[i + 1 : i + 5]
        ):
            cut = i
            break
    if cut is None:
        return body
    kept = "\n".join(lines[:cut]).strip()
    if len(kept) < _QUOTE_MIN_KEEP:
        return body
    return f"{kept}\n{QUOTE_OMITTED}"


def _format_size(n: int) -> str:
    """Tamaño legible en base 1000 con aritmética ENTERA (sin floats ni `round()`: el banker's
    rounding de Python y el redondeo de JS divergen — la paridad con el port TS exige que ambos
    hagan exactamente `(n + mitad) // unidad`)."""
    if n >= 1_000_000:
        tenths = (n + 50_000) // 100_000
        return f"{tenths // 10}.{tenths % 10} MB"
    if n >= 1_000:
        return f"{(n + 500) // 1_000} KB"
    return f"{n} B"


def _attachments_manifest(payload: dict[str, Any]) -> str:
    """`[Adjuntos: …]` desde los declarados, o "" (sin/mal formados ⇒ render previo intacto)."""
    atts = payload.get("attachments")
    if not isinstance(atts, list):
        return ""
    items: list[str] = []
    for raw in atts:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("filename") or raw.get("content_type") or "adjunto")
        size = raw.get("size")
        # bool excluido a mano (en Python es subtipo de int; el port TS exige typeof "number").
        size_n = 0
        if isinstance(size, (int, float)) and not isinstance(size, bool) and size > 0:
            size_n = int(size)
        items.append(f"{name} ({_format_size(size_n)})" if size_n > 0 else name)
    if not items:
        return ""
    return "[Adjuntos: " + ", ".join(items) + "]"


def render_payload(payload: dict[str, Any], ocr_text: str = "") -> str:
    """`{sender}: {texto}` a partir del payload, probando las claves de cada fuente.

    Si `ocr_text` no está vacío, se agrega como una sección al final del cuerpo.
    """
    sender = ""
    frm = payload.get("from")
    if payload.get("is_self") is True and isinstance(frm, dict):
        # Correo ESCRITO por la persona (carpeta de enviados): misma perspectiva que en los chats.
        sender = "yo (la propia persona)"
    elif isinstance(frm, dict):
        # `Nombre <email>`: el EMAIL del remitente es señal (el dominio dice quién manda). Antes
        # solo iba el nombre y el dominio quedaba invisible para extracción/resolución.
        name = str(frm.get("name") or "").strip()
        email = str(frm.get("email") or "").strip()
        sender = f"{name} <{email}>" if name and email else (name or email)
    snd = payload.get("sender")
    if not sender and isinstance(snd, dict):
        if snd.get("is_self"):
            # Mensaje PROPIO (chats): el LLM tiene que saber que lo mandó la persona —una foto de
            # su autoevaluación llena, un «ya lo mandé»— para no pedirle hacer lo ya hecho.
            sender = "yo (la propia persona)"
        else:
            sender = str(snd.get("display_name") or snd.get("username") or "")
    if not sender:
        sender = str(payload.get("account") or payload.get("chat_title") or "")

    parts: list[str] = []
    subject = payload.get("subject")
    if subject:
        parts.append(f"Asunto: {subject}")
    # Documentos (DocumentPayload): el archivo ES el mensaje; su nombre encabeza (un
    # «extracto-agosto.pdf» ya dice de qué se trata) y el contenido llega por el OCR.
    filename = payload.get("filename") if "captured_from" in payload else None
    if filename:
        origin = str(payload.get("captured_from") or "")
        parts.append(f"Documento: {filename}" + (f" ({origin})" if origin else ""))
    # Notas (NotePayload): no hay asunto; el título encabeza y la ruta ubica la página.
    title = payload.get("title") if "page_id" in payload else None
    if title:
        path = payload.get("path")
        crumbs = " > ".join(str(x) for x in path) if isinstance(path, list) and path else ""
        parts.append(f"Título: {title}" + (f" ({crumbs})" if crumbs else ""))
    body = payload.get("body_text") or payload.get("text") or payload.get("media_caption") or ""
    if body:
        # Solo en correos (tienen asunto): los chats no citan con encabezados.
        parts.append(strip_quoted_replies(str(body)) if "subject" in payload else str(body))
    manifest = _attachments_manifest(payload)
    if manifest:
        parts.append(manifest)
    if ocr_text.strip():
        parts.append(f"[Texto en imágenes adjuntas]:\n{ocr_text.strip()}")

    text = "\n".join(parts).strip()
    return f"{sender}: {text}" if sender else text
