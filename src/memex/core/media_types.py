"""Whitelists de content-type de media + helper para construir `MediaBlob`.

Lado-INGESTOR (ADR-001): módulo puro — solo stdlib y `MediaBlob` de `core.source`,
SIN DB ni object storage. Lo comparten los ingestors que extraen bytes de adjuntos/
media para que el borde de ingest los suba a MinIO + OCR:

- IMAP: imágenes + PDF + ZIP (`MEDIA_CONTENT_TYPES`).
- Social (Apify): imágenes + video crudo (`SOCIAL_MEDIA_CONTENT_TYPES`).

Es DISTINTO de `core.media`, que es lado-servidor (persiste `media_assets`, toca DB).
La whitelist vive acá, en un solo lugar, para que IMAP y social no diverjan.

El worker `memex-ocr` solo procesa imágenes (y PDF por capa de texto); el video se
guarda como `media_asset` pero no se OCR-ea — viaja por el mismo canal `SourceRecord.media`.
"""

from __future__ import annotations

import base64
import hashlib

from memex.core.source import MediaBlob

#: Imágenes que extraemos para OCR. `image/jpg` es no-estándar pero algunos clientes lo emiten.
IMAGE_CONTENT_TYPES = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/jpg",
        "image/gif",
        "image/webp",
        "image/bmp",
        "image/tiff",
    }
)

#: PDF + ZIP: el worker `memex-ocr` los procesa (PDF por capa de texto + visión; ZIP
#: descomprimiendo y ruteando sus entradas).
DOCUMENT_CONTENT_TYPES = frozenset(
    {
        "application/pdf",
        "application/zip",
        "application/x-zip-compressed",
        "application/zip-compressed",
        "multipart/x-zip",
    }
)

#: Video crudo (se guarda en MinIO; NO se OCR-ea). Lo bajan las sources sociales.
VIDEO_CONTENT_TYPES = frozenset(
    {
        "video/mp4",
        "video/quicktime",
        "video/webm",
        "video/x-msvideo",
        "video/x-matroska",
        "video/mpeg",
        "video/3gpp",
    }
)

#: Adjuntos de email que extraemos: imágenes + PDF + ZIP (sin video).
MEDIA_CONTENT_TYPES = IMAGE_CONTENT_TYPES | DOCUMENT_CONTENT_TYPES

#: Media de posts sociales que bajamos: imágenes + video crudo.
SOCIAL_MEDIA_CONTENT_TYPES = IMAGE_CONTENT_TYPES | VIDEO_CONTENT_TYPES

#: Tope de bytes por adjunto/media (default 10 MiB). Arriba de esto se saltea + loguea.
DEFAULT_MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024

#: Piso de bytes por imagen/media (default 1 KiB). Debajo de esto se saltea + loguea: casi seguro
#: es un tracking pixel 1x1 o un logo/spacer de firma, no contenido (recibo, captura) — no vale el
#: costo de subirlo a MinIO + OCR. Romo a propósito: puede descartar contenido legítimo diminuto
#: (QR/miniatura chica); es un knob conservador, fácil de subir/bajar.
DEFAULT_MIN_MEDIA_BYTES = 1024


def normalize_content_type(value: str | None) -> str:
    """Content-type en minúsculas y sin parámetros (`image/jpeg; charset=x` → `image/jpeg`)."""
    if not value:
        return ""
    return value.split(";", 1)[0].strip().lower()


#: Content-types genéricos con los que algunos remitentes mandan un PDF o una imagen (Trenia manda
#: el billete como `application/octet-stream`): ahí manda la extensión del nombre.
_GENERICOS = frozenset(
    {
        "",
        "application/octet-stream",
        "binary/octet-stream",
        "application/x-download",
        "application/force-download",
        "application/unknown",
    }
)
_POR_EXTENSION = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "zip": "application/zip",
}


def media_type_for(content_type: str | None, filename: str | None) -> str:
    """El content-type real de un adjunto: el declarado, o, si es genérico, el de la extensión
    del nombre (`XK4T9P.pdf` como octet-stream → `application/pdf`)."""
    ct = normalize_content_type(content_type)
    if ct in _GENERICOS and filename and "." in filename:
        return _POR_EXTENSION.get(filename.rsplit(".", 1)[1].strip().lower(), ct)
    return ct


#: Lado mínimo con el que una imagen chica igual es contenido: un QR de check-in pesa menos de
#: 1 KiB; un pixel de rastreo mide 1x1 y un separador de firma unos pocos px de alto.
MIN_CONTENT_IMAGE_PX = 64


_FIRMA_PNG = bytes([0x89]) + b"PNG" + bytes([0x0D, 0x0A, 0x1A, 0x0A])


def image_size(data: bytes) -> tuple[int, int] | None:
    """(ancho, alto) de un PNG o GIF leyendo su cabecera; None si no es uno de esos."""
    if data[:8] == _FIRMA_PNG and data[12:16] == b"IHDR" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    return None


def es_imagen_chica_con_contenido(data: bytes) -> bool:
    """Una imagen bajo el piso de bytes que igual vale guardar (un QR), por sus dimensiones."""
    size = image_size(data)
    return size is not None and min(size) >= MIN_CONTENT_IMAGE_PX


def make_media_blob(data: bytes, *, content_type: str, filename: str | None) -> MediaBlob:
    """Construye un `MediaBlob` desde bytes: sha256 (content-address) + base64 (wire JSON)."""
    return MediaBlob(
        sha256=hashlib.sha256(data).hexdigest(),
        content_type=content_type,
        filename=filename,
        size=len(data),
        data_b64=base64.b64encode(data).decode("ascii"),
    )
