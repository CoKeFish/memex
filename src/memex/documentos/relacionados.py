"""Los documentos de algo (un vuelo, una reserva, un trámite): los mensajes de donde salió con lo
que hace falta tener a mano. El dueño (2026-10-19): «tengo mi vuelo, necesito poder ver
información adicional: el tiquete, pasajes, reservaciones».

Casi nunca es un PDF: el tiquete de una agencia llega como correo (código de reserva, número de
tiquete, itinerario en el cuerpo). Por eso cada mensaje trae:
- los CÓDIGOS que se leen del texto (reserva/localizador, tiquete electrónico), deterministas;
- los ENLACES que sirven (la reunión, la página del evento, la inscripción), ver `enlaces.py`;
- sus ADJUNTOS (PDF, imágenes), con cuántas páginas tiene un PDF para verlo página a página;
- y se puede LEER entero dentro de la app (`lectura`), sin depender de abrir el correo.
Los mensajes con códigos o adjuntos van primero: son los documentos; el resto es contexto.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from sqlalchemy import text

from memex.documentos.enlaces import enlaces_de
from memex.logging import get_logger

_log = get_logger("memex.documentos.relacionados")

MAX_MENSAJES = 60
#: Un boletín largo pasa de 30 mil caracteres y lo que se busca suele ir al final.
_MAX_LECTURA = 80_000

#: «Reservation Code: HZKTWQ», «Código de reserva: **7HZKTW*», «Booking HZKTWQ», «PNR ABC123»:
#: la palabra clave (sin importar mayúsculas) y un código de 5-8 caracteres EN MAYÚSCULAS con al
#: menos una letra (para no confundirlo con un año o un precio).
_RESERVA = re.compile(
    r"(?i:reservation|booking|confirmation|reserva|localizador|pnr|record locator)"
    r"[^A-Za-z0-9]{0,40}?(?:(?i:[a-z() ]){0,24}[:#*\s]+)?\**([A-Z0-9]{5,8})\b"
)
#: «Ticket Number(s): Document 9990001112223», «número de tiquete 9990001112223»: 13 dígitos.
_TIQUETE = re.compile(r"(?i:ticket|tiquete|boleto|e-ticket)[^0-9]{0,40}?(\d{13})\b")
#: Reservas solo numéricas (agencias): «reserva 100200300400».
_RESERVA_NUM = re.compile(r"(?i:reserva|booking|pedido|orden)[^0-9]{0,20}?(\d{8,14})\b")
_PALABRAS_NO = frozenset({"CODE", "CODES", "NUMBER", "STATUS", "PENDING", "CONFIRMED", "TICKET"})


def codigos(texto: str) -> list[dict[str, str]]:
    """Códigos útiles del texto, sin repetir, en el orden en que aparecen."""
    out: list[dict[str, str]] = []
    vistos: set[str] = set()

    def add(tipo: str, valor: str) -> None:
        if valor in vistos:
            return
        vistos.add(valor)
        out.append({"tipo": tipo, "valor": valor})

    for m in _RESERVA.finditer(texto):
        v = m.group(1)
        if v in _PALABRAS_NO or not re.search(r"[A-Z]", v) or v.isdigit():
            continue
        add("reserva", v)
    for m in _TIQUETE.finditer(texto):
        add("tiquete", m.group(1))
    for m in _RESERVA_NUM.finditer(texto):
        add("reserva", m.group(1))
    return out[:8]


def _texto(payload: dict[str, Any]) -> str:
    for k in ("body_text", "text", "caption", "media_caption", "ocr_text"):
        v = payload.get(k)
        if isinstance(v, str) and v.strip():
            return v
    return ""


def _paginas(blob: bytes) -> int:
    import pymupdf

    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        return int(doc.page_count)


def _peso(d: dict[str, Any]) -> int:
    tiquete = any(c["tipo"] == "tiquete" for c in d["codigos"])
    return 3 * len(d["adjuntos"]) + 2 * tiquete + len(d["codigos"])


def relacionados(
    conn: Any,
    user_id: int,
    inbox_ids: Sequence[int],
    *,
    store: Any | None = None,
    titulo: str | None = None,
) -> list[dict[str, Any]]:
    """Cada mensaje (de los pedidos) con sus códigos, enlaces y adjuntos. `store` (MinIO) para
    contar las páginas de un PDF; sin él, `paginas` = None. `titulo` = de qué se buscan los enlaces
    (el nombre del evento o la tarea): en un boletín con muchos, solo valen los de su mención."""
    from memex.api.routers.inbox import _FUENTE, _asunto, _remitente, gmail_url

    ids = sorted({int(i) for i in inbox_ids})[:MAX_MENSAJES]
    if not ids:
        return []
    rows = (
        conn.execute(
            text(
                """
                SELECT i.id, i.occurred_at, i.payload, s.type AS stype,
                       a.provider AS aprov, a.metadata->>'email' AS aemail
                  FROM inbox i
                  JOIN sources s ON s.id = i.source_id
                  LEFT JOIN accounts a ON a.id = s.account_id
                 WHERE i.user_id = :u AND i.id = ANY(:ids)
                """
            ),
            {"u": user_id, "ids": ids},
        )
        .mappings()
        .all()
    )
    media = (
        conn.execute(
            text(
                """
                SELECT id, inbox_id, filename, content_type, size_bytes, object_key, ocr_text
                  FROM media_assets WHERE user_id = :u AND inbox_id = ANY(:ids) ORDER BY id
                """
            ),
            {"u": user_id, "ids": ids},
        )
        .mappings()
        .all()
    )
    adjuntos: dict[int, list[dict[str, Any]]] = {}
    for m in media:
        paginas = None
        if store is not None and str(m["content_type"]) == "application/pdf":
            try:
                paginas = _paginas(store.get(str(m["object_key"])))
            except Exception as e:  # un PDF roto no tumba la lista
                _log.warning("documentos.paginas_fallo", media_id=m["id"], error=str(e)[:200])
        adjuntos.setdefault(int(m["inbox_id"]), []).append(
            {
                "id": int(m["id"]),
                "filename": m["filename"] or "adjunto",
                "content_type": str(m["content_type"]),
                "size_bytes": int(m["size_bytes"] or 0),
                "paginas": paginas,
            }
        )
    out: list[dict[str, Any]] = []
    for r in rows:
        payload = r["payload"] or {}
        stype = str(r["stype"])
        es_gmail = stype == "imap" and r["aprov"] == "google"
        mid = payload.get("message_id")
        texto = _texto(payload)
        ocr = " ".join(str(m["ocr_text"] or "") for m in media if int(m["inbox_id"]) == r["id"])
        adj = adjuntos.get(int(r["id"]), [])
        cods = codigos(f"{texto}\n{ocr}")
        out.append(
            {
                "id": int(r["id"]),
                "fuente": "Gmail" if es_gmail else _FUENTE.get(stype, stype.capitalize()),
                "asunto": _asunto(payload),
                "remitente": _remitente(payload),
                "fecha": r["occurred_at"],
                "url_externa": (
                    gmail_url(str(mid or ""), r["aemail"], payload.get("gmail_thrid"))
                    if es_gmail and (mid or payload.get("gmail_thrid"))
                    else None
                ),
                "codigos": cods,
                "enlaces": [e.dict() for e in enlaces_de(texto, titulo)],
                "adjuntos": adj,
                "es_documento": bool(cods or adj),
            }
        )
    # Lo que más datos trae primero (adjuntos, tiquete, códigos): la confirmación con el tiquete
    # gana a la publicidad de la aerolínea que solo menciona la reserva; a igual peso, lo nuevo.
    out.sort(key=lambda d: (-_peso(d), -d["fecha"].timestamp()))
    return out


def lectura(conn: Any, user_id: int, inbox_id: int) -> dict[str, Any] | None:
    """Un mensaje para leerlo entero en la app: asunto, quién, cuándo y el texto (con el de sus
    adjuntos leídos por OCR al final)."""
    from memex.api.routers.inbox import _asunto, _remitente

    r = conn.execute(
        text("SELECT id, occurred_at, payload FROM inbox WHERE user_id = :u AND id = :i"),
        {"u": user_id, "i": inbox_id},
    ).first()
    if r is None:
        return None
    payload = r[2] or {}
    cuerpo = _texto(payload)
    cuerpo = re.sub(r"\n{3,}", "\n\n", cuerpo.replace("\r\n", "\n")).strip()
    ocr = conn.execute(
        text(
            "SELECT filename, ocr_text FROM media_assets WHERE user_id = :u AND inbox_id = :i "
            "AND COALESCE(ocr_text, '') <> '' ORDER BY id"
        ),
        {"u": user_id, "i": inbox_id},
    ).all()
    for fn, t in ocr:
        cuerpo += f"\n\n— Adjunto: {fn} —\n{str(t).strip()}"
    return {
        "id": int(r[0]),
        "asunto": _asunto(payload),
        "remitente": _remitente(payload),
        "fecha": r[1],
        "texto": cuerpo[:_MAX_LECTURA],
        "codigos": codigos(cuerpo),
    }


def pagina_png(blob: bytes, n: int, *, zoom: float = 2.0) -> bytes:
    """La página `n` (desde 1) de un PDF como PNG: en el celular un PDF no se abre dentro de la
    app, una imagen sí."""
    import pymupdf

    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        if n < 1 or n > doc.page_count:
            raise IndexError(n)
        pix = doc[n - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        return bytes(pix.tobytes("png"))
