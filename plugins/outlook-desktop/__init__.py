"""Plugin de cliente local: lee Inbox desde Outlook desktop vía COM/MAPI.

Pattern: misma idea que `danilo-corp-bridge.sources.outlook` — se apoya en la
sesión de Outlook ya autenticada en este Windows. No pide credenciales
propias, no expone secretos, no necesita IMAP (que de todos modos suele estar
deshabilitado en tenants corporativos de Microsoft 365).

Produce `SourceRecord` con `EmailPayload` (mismo shape que el IMAP source),
para que el procesador downstream trate emails Outlook+IMAP uniformemente.

Requiere:
- Windows con Outlook desktop instalado y configurado con la cuenta deseada.
- `pywin32` instalado en el venv del cliente local.
"""

from __future__ import annotations

import email.utils
import html
import re
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict

from memex.core.html_text import html_to_text, with_image_text
from memex.core.media_types import (
    DEFAULT_MAX_ATTACHMENT_BYTES,
    DEFAULT_MIN_MEDIA_BYTES,
    MEDIA_CONTENT_TYPES,
    es_imagen_chica_con_contenido,
    make_media_blob,
    media_type_for,
)
from memex.core.payloads import (
    Address,
    Attachment,
    BasePayload,
    EmailPayload,
    msgid_dedupe_key,
)
from memex.core.source import HealthResult, MediaBlob, Source, SourceKind, SourceRecord
from memex.logging import get_logger

# ---------------- LocalPlugin contract -----------------------------------------

name = "outlook-desktop"
version = "0.1.0"
source_type = "outlook"
default_schedule = "PT5M"


def _parse_iso_dt(val: Any) -> datetime | None:
    """Parsea un ISO-8601 (date o datetime) a datetime UTC-aware. None si vacío."""
    if not val:
        return None
    dt = datetime.fromisoformat(str(val))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def build_source(local_config: Mapping[str, Any]) -> Source:
    # `backfill_since`/`backfill_until` (contrato de backfill del cliente local): si vienen, la
    # corrida es un BACKFILL de la ventana [since, until) — ignora el checkpoint incremental y NO
    # aplica el cap por-corrida (rinde toda la ventana).
    return _OutlookSource(
        account=local_config.get("account"),
        max_items_per_run=int(local_config.get("max_items_per_run", 100)),
        since_days=int(local_config.get("since_days", 7)),
        max_body_bytes=int(local_config.get("max_body_bytes", 524288)),
        extract_media=bool(local_config.get("extract_media", True)),
        max_attachment_bytes=int(
            local_config.get("max_attachment_bytes", DEFAULT_MAX_ATTACHMENT_BYTES)
        ),
        backfill_since=_parse_iso_dt(local_config.get("backfill_since")),
        backfill_until=_parse_iso_dt(local_config.get("backfill_until")),
    )


def validate_requirements(local_config: Mapping[str, Any]) -> list:
    from memex_local_client.protocol import Problem

    problems: list[Problem] = []
    accs: list[str] = []
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except ImportError as e:
        problems.append(
            Problem(
                "error",
                "pywin32-missing",
                f"pywin32 no instalado en el venv del cliente local: {e}",
            )
        )
        return problems

    try:
        pythoncom.CoInitialize()
        app = win32com.client.Dispatch("Outlook.Application")
        ns = app.GetNamespace("MAPI")
        accs = [acc.SmtpAddress for acc in ns.Accounts]
        if not accs:
            problems.append(
                Problem("error", "no-outlook-accounts", "Outlook no tiene cuentas configuradas")
            )
    except Exception as e:
        problems.append(
            Problem(
                "error",
                "outlook-unavailable",
                f"no se pudo abrir Outlook COM: {type(e).__name__}: {e}",
            )
        )
        return problems
    finally:
        with suppress(Exception):
            pythoncom.CoUninitialize()

    account = local_config.get("account")
    if account and isinstance(account, str) and account not in accs:
        problems.append(
            Problem(
                "error",
                "account-not-found",
                f"cuenta {account!r} no está en Outlook. Disponibles: {accs}",
            )
        )
    return problems


def identity(local_config: Mapping[str, Any]) -> str | None:
    """El correo de la cuenta (hook opcional del contrato): memex lo guarda en la fuente y así sabe
    cuál es «la persona» en el Para/CC de lo que llega por Outlook."""
    account = local_config.get("account")
    if isinstance(account, str) and account.strip():
        return account.strip()
    pythoncom, win32com = _lazy_com()
    pythoncom.CoInitialize()
    try:
        ns = win32com.Dispatch("Outlook.Application").GetNamespace("MAPI")
        for acc in ns.Accounts:
            if acc.SmtpAddress:
                return str(acc.SmtpAddress)
        return None
    finally:
        with suppress(Exception):
            pythoncom.CoUninitialize()


def deliver_drafts(
    local_config: Mapping[str, Any], drafts: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Hook opcional del contrato: deja en Outlook los borradores de respuesta que sugiere memex.

    Por cada uno abre el correo original, hace «Responder» (Outlook arma el hilo, el asunto y la
    cita como siempre), pone el borrador arriba y lo GUARDA en Borradores. Nunca envía: la persona
    lo revisa, completa lo que está entre corchetes y lo manda ella."""
    del local_config
    pythoncom, win32com = _lazy_com()
    pythoncom.CoInitialize()
    out: list[dict[str, Any]] = []
    try:
        ns = win32com.Dispatch("Outlook.Application").GetNamespace("MAPI")
        for d in drafts:
            rid = int(d["id"])
            try:
                ext = str(d.get("external_id") or "")
                if not ext.startswith("outlook:"):
                    raise ValueError(f"no es un correo de Outlook: {ext!r}")
                original = ns.GetItemFromID(ext.removeprefix("outlook:"))
                reply = original.Reply()
                reply.HTMLBody = con_borrador(str(reply.HTMLBody or ""), str(d.get("cuerpo") or ""))
                reply.Save()
                out.append({"id": rid, "ok": True, "ref": str(reply.EntryID or "")})
            except Exception as e:
                out.append({"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}"})
    finally:
        with suppress(Exception):
            pythoncom.CoUninitialize()
    return out


def borrador_html(cuerpo: str) -> str:
    """El texto del borrador como HTML (escapado, con sus saltos de línea), para ir encima de la
    cita que arma Outlook."""
    parrafos = "<br>".join(html.escape(linea) for linea in cuerpo.rstrip().splitlines())
    return f'<div style="font-family:Calibri,Arial,sans-serif;font-size:11pt">{parrafos}</div><br>'


def con_borrador(html_respuesta: str, cuerpo: str) -> str:
    """El HTML de «Responder» con el borrador al principio del `<body>` (antes de la cita)."""
    bloque = borrador_html(cuerpo)
    m = re.search(r"<body[^>]*>", html_respuesta, re.I)
    if m is None:
        return bloque + html_respuesta
    return html_respuesta[: m.end()] + bloque + html_respuesta[m.end() :]


# ---------------- internals ----------------------------------------------------

OL_FOLDER_SENT_MAIL = 5
OL_FOLDER_INBOX = 6
OL_FOLDER_DRAFTS = 16
OL_MAIL_ITEM_CLASS = 43
# `Recipient.Type` de un correo: Para / CC (CCO solo existe en lo que uno mismo envía).
OL_TO = 1
OL_CC = 2

PR_INTERNET_MESSAGE_ID = "http://schemas.microsoft.com/mapi/proptag/0x1035001F"
PR_SMTP_ADDRESS = "http://schemas.microsoft.com/mapi/proptag/0x39FE001E"
PR_TRANSPORT_MESSAGE_HEADERS = "http://schemas.microsoft.com/mapi/proptag/0x007D001E"
PR_IN_REPLY_TO_ID = "http://schemas.microsoft.com/mapi/proptag/0x1042001F"
PR_INTERNET_REFERENCES = "http://schemas.microsoft.com/mapi/proptag/0x1039001F"


def _lazy_com() -> tuple[Any, Any]:
    import pythoncom  # type: ignore
    import win32com.client  # type: ignore

    return pythoncom, win32com.client


def _safe_get(obj: Any, attr: str, default: Any = None) -> Any:
    try:
        return getattr(obj, attr)
    except Exception:
        return default


def _safe_prop(item: Any, tag: str) -> str:
    try:
        v = item.PropertyAccessor.GetProperty(tag)
        return str(v) if v is not None else ""
    except Exception:
        return ""


def _resolve_smtp(item: Any) -> str:
    sender_type = _safe_get(item, "SenderEmailType", "")
    addr = _safe_get(item, "SenderEmailAddress", "") or ""
    if sender_type == "EX":
        try:
            ae = item.Sender
            if ae is not None:
                ex = ae.GetExchangeUser()
                if ex and ex.PrimarySmtpAddress:
                    return str(ex.PrimarySmtpAddress)
        except Exception:
            pass
        try:
            pa = item.Sender.PropertyAccessor
            smtp = pa.GetProperty(PR_SMTP_ADDRESS)
            if smtp:
                return str(smtp)
        except Exception:
            pass
    return addr or ""


def _parse_headers(raw: str) -> dict[str, str]:
    if not raw:
        return {}
    out: dict[str, str] = {}
    current: str | None = None
    for line in raw.splitlines():
        if not line:
            continue
        if line[0] in (" ", "\t") and current:
            out[current] = out[current] + " " + line.strip()
            continue
        if ":" in line:
            key, _, val = line.partition(":")
            key = key.strip().lower()
            out[key] = val.strip()
            current = key
    return out


def _local_tz() -> tzinfo:
    """Zona horaria de la máquina donde corre Outlook (la misma con la que Outlook muestra las
    horas). `datetime.now().astimezone()` la resuelve sin depender de tzdata."""
    tz = datetime.now().astimezone().tzinfo
    return tz if tz is not None else UTC


def com_wallclock_to_utc(value: Any, *, local_tz: tzinfo | None = None) -> datetime | None:
    """Convierte una fecha COM de Outlook (`ReceivedTime`, `SentOn`) a UTC de verdad.

    pywin32 entrega `pywintypes.datetime(..., tzinfo=TimeZoneInfo('GMT Standard Time', True))`:
    el RELOJ es la hora LOCAL de la máquina (así la muestra Outlook) pero viene etiquetado como
    UTC. Tomarlo tal cual adelantaba/atrasaba cada correo por el offset local (en Bogotá, 5 h:
    17:07Z guardado para un envío real de 22:07Z, como prueba el timestamp embebido en los
    Message-ID de Amazon SES). Regla: descartar la etiqueta, interpretar el reloj en la zona local
    y pasar a UTC. `local_tz` inyectable para tests.
    """
    if value is None:
        return None
    try:
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except Exception:
        return None
    wall = dt.replace(tzinfo=None)
    return wall.replace(tzinfo=local_tz or _local_tz()).astimezone(UTC)


def _received_dt(item: Any, *, local_tz: tzinfo | None = None) -> datetime:
    dt = com_wallclock_to_utc(_safe_get(item, "ReceivedTime"), local_tz=local_tz)
    return dt if dt is not None else datetime.now(UTC)


def header_date(headers: dict[str, str]) -> datetime | None:
    """La cabecera `Date:` del correo (con su offset), como hace el parser IMAP: es la hora del
    ENVÍO según el remitente y no depende del reloj ni de la zona de la máquina local."""
    raw = headers.get("date")
    if not raw:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt = dt.astimezone(UTC)
    lower = datetime(2000, 1, 1, tzinfo=UTC)
    upper = datetime.now(UTC) + timedelta(days=1)
    return dt if lower <= dt <= upper else None


def _body_text(item: Any, max_bytes: int) -> tuple[str, bool]:
    """El cuerpo de texto de Outlook MÁS el texto de las imágenes del HTML.

    `item.Body` es el render de texto plano y ahí las imágenes no existen. Un boletín puede llevar
    el nombre del evento y la fecha adentro de un PNG (el bootcamp de FIB, 2026-09-14: el cuerpo
    decía «Te invitamos a nuestro bootcamp virtual» y nada más), y ese texto solo está en el `alt`
    del `HTMLBody`. No se descarga ninguna imagen: el `alt` viaja en el propio correo.
    """
    body = _safe_get(item, "Body", "") or ""
    if isinstance(body, bytes):
        body = body.decode("utf-8", errors="replace")
    body = _add_image_text(item, body)
    enc = body.encode("utf-8", errors="replace")
    if len(enc) > max_bytes:
        return enc[:max_bytes].decode("utf-8", errors="replace") + "\n\n[...truncated]", True
    return body, False


def _add_image_text(item: Any, body: str) -> str:
    """Suma al cuerpo los `alt` del HTML que no estén ya dichos. Si Outlook no da `HTMLBody` o
    viene roto, se devuelve el cuerpo tal cual: esto NUNCA debe tumbar la ingesta de un correo."""
    html = _safe_get(item, "HTMLBody", "") or ""
    if isinstance(html, bytes):
        html = html.decode("utf-8", errors="replace")
    if not html.strip():
        return body
    try:
        _, alts = html_to_text(html)
    except Exception as e:  # el COM de Outlook devuelve cosas raras; no vale perder el correo
        get_logger("memex_local.outlook").warning(
            "outlook.html_alt.failed", exc_type=type(e).__name__, exc_msg=str(e)
        )
        return body
    return with_image_text(body, alts)


#: `Attachment.Type` de Outlook: solo los adjuntos «por valor» son archivos que se pueden guardar
#: (los demás son vínculos, objetos OLE o correos embebidos).
OL_BY_VALUE = 1
PR_ATTACH_MIME_TAG = "http://schemas.microsoft.com/mapi/proptag/0x370E001F"
PR_ATTACH_CONTENT_ID = "http://schemas.microsoft.com/mapi/proptag/0x3712001F"


def _attach_prop(att: Any, tag: str) -> str:
    try:
        return str(att.PropertyAccessor.GetProperty(tag) or "").strip()
    except Exception:
        return ""


def attachments(
    item: Any, *, extract: bool, max_bytes: int, min_bytes: int = DEFAULT_MIN_MEDIA_BYTES
) -> tuple[list[Attachment], list[MediaBlob]]:
    """La lista de adjuntos (siempre) y los BYTES de los que son imagen/PDF/zip (con `extract`).

    Hasta 2026-10-21 Outlook no mandaba ninguno: la carta de invitación a una hackatón llegó como
    PDF adjunto y memex vio solo «Adjunto encontrarás…». Mismos filtros que IMAP: tipo en
    `MEDIA_CONTENT_TYPES` (por mime o por extensión), tope `max_bytes` y piso `min_bytes` salvo
    imagen con tamaño real (un QR chico). COM solo deja leer los bytes guardando a disco: va a un
    temporal que se borra. Un adjunto que falla se saltea; NUNCA tumba el correo."""
    log = get_logger("memex_local.outlook")
    meta: list[Attachment] = []
    blobs: list[MediaBlob] = []
    atts = _safe_get(item, "Attachments")
    n = int(_safe_get(atts, "Count", 0) or 0) if atts is not None else 0
    if n == 0:
        return meta, blobs
    with tempfile.TemporaryDirectory(prefix="memex-outlook-") as tmp:
        for i in range(1, n + 1):
            try:
                att = atts.Item(i)
                filename = str(_safe_get(att, "FileName", "") or "") or None
                size = int(_safe_get(att, "Size", 0) or 0)
                ctype = media_type_for(_attach_prop(att, PR_ATTACH_MIME_TAG) or None, filename)
                meta.append(
                    Attachment(
                        filename=filename,
                        content_type=ctype or "application/octet-stream",
                        size=size,
                        content_id=_attach_prop(att, PR_ATTACH_CONTENT_ID) or None,
                    )
                )
                if (
                    not extract
                    or _safe_get(att, "Type") != OL_BY_VALUE
                    or ctype not in MEDIA_CONTENT_TYPES
                    or size > max_bytes + 4096  # `Size` incluye algo de metadata MAPI
                ):
                    continue
                path = Path(tmp) / f"{i}"
                att.SaveAsFile(str(path))
                data = path.read_bytes()
                if not data or len(data) > max_bytes:
                    continue
                if len(data) < min_bytes and not es_imagen_chica_con_contenido(data):
                    continue
                blobs.append(make_media_blob(data, content_type=ctype, filename=filename))
            except (
                Exception
            ) as e:  # COM raro, archivo bloqueado: se pierde ese adjunto, no el correo
                log.warning(
                    "outlook.attachment.failed", index=i, exc_type=type(e).__name__, exc_msg=str(e)
                )
    return meta, blobs


def _recipient_smtp(rcpt: Any) -> str:
    """El SMTP real de un destinatario. Un usuario del mismo tenant viene como dirección de Exchange
    («/O=EXCHANGELABS/…»), no como correo: se resuelve por el usuario de Exchange o la propiedad
    SMTP, igual que el remitente."""
    ae = _safe_get(rcpt, "AddressEntry")
    if ae is not None:
        if _safe_get(ae, "Type") == "EX":
            try:
                ex = ae.GetExchangeUser()
                if ex and ex.PrimarySmtpAddress:
                    return str(ex.PrimarySmtpAddress)
            except Exception:
                pass
        smtp = _safe_prop(ae, PR_SMTP_ADDRESS)
        if smtp:
            return smtp
    smtp = _safe_prop(rcpt, PR_SMTP_ADDRESS)
    if smtp:
        return smtp
    addr = str(_safe_get(rcpt, "Address", "") or "")
    return addr if "@" in addr else ""


def _addresses_from_header(value: str) -> list[Address]:
    """`To:`/`Cc:` de las cabeceras de transporte («Nombre <a@b>, c@d»)."""
    return [
        Address(email=addr, name=name or None)
        for name, addr in email.utils.getaddresses([value or ""])
        if "@" in addr
    ]


def recipients(item: Any, headers: Mapping[str, str]) -> tuple[list[Address], list[Address]]:
    """(Para, CC) del correo con direcciones reales.

    `item.To`/`item.CC` traen solo los NOMBRES visibles («Rivera Mateo; Estudiantes DIND»), sin
    correo: memex guardaba la lista vacía y no podía distinguir un correo dirigido a la persona de
    uno a toda la carrera (2026-10-20). La colección `Recipients` sí trae la dirección y si va en
    Para o en CC; las cabeceras de transporte quedan de respaldo."""
    to: list[Address] = []
    cc: list[Address] = []
    rs = _safe_get(item, "Recipients")
    count = int(_safe_get(rs, "Count", 0) or 0) if rs is not None else 0
    for i in range(1, count + 1):  # las colecciones COM empiezan en 1
        try:
            rcpt = rs.Item(i)
        except Exception:
            continue
        smtp = _recipient_smtp(rcpt)
        if not smtp:
            continue
        addr = Address(email=smtp, name=str(_safe_get(rcpt, "Name", "") or "") or None)
        kind = _safe_get(rcpt, "Type")
        if kind == OL_TO:
            to.append(addr)
        elif kind == OL_CC:
            cc.append(addr)
    if not to and not cc:
        to = _addresses_from_header(headers.get("to", ""))
        cc = _addresses_from_header(headers.get("cc", ""))
    return to, cc


class OutlookConfig(BaseModel):
    """Config del plugin Outlook (lo que `build_source` lee del TOML local).

    Declara la forma que `config_schema` valida en el borde — el plugin es push-only
    (no se hace fetch server-side), así que esto sirve al contrato/discovery, no a un
    SourceFactory de pull.
    """

    account: str | None = None
    max_items_per_run: int = 100
    since_days: int = 7
    max_body_bytes: int = 524288
    extract_media: bool = True
    max_attachment_bytes: int = DEFAULT_MAX_ATTACHMENT_BYTES

    model_config = ConfigDict(extra="forbid")


class OutlookCursor(BaseModel):
    """Checkpoint del source Outlook: la hora del último correo flusheado de cada carpeta
    (`ReceivedTime` de la bandeja de entrada, `SentOn` de Enviados).

    `None` (cursor fresco) → el primer fetch de esa carpeta arranca en `now - since_days`.
    """

    last_received_at: datetime | None = None
    last_sent_at: datetime | None = None

    model_config = ConfigDict(frozen=True, extra="forbid")


@dataclass
class _OutlookSource:
    """Implementa `memex.core.source.Source[OutlookCursor]` leyendo de Outlook desktop."""

    account: str | None
    max_items_per_run: int
    since_days: int
    max_body_bytes: int
    extract_media: bool = True
    max_attachment_bytes: int = DEFAULT_MAX_ATTACHMENT_BYTES
    backfill_since: datetime | None = None
    backfill_until: datetime | None = None
    #: Nombre de la carpeta de Enviados (lo fija `fetch`): cada carpeta avanza su propio cursor.
    sent_folder_name: str | None = None

    type: ClassVar[str] = "outlook"
    kind: ClassVar[SourceKind] = SourceKind.EMAIL
    payload_schema: ClassVar[type[BasePayload]] = EmailPayload
    config_schema: ClassVar[type[BaseModel]] = OutlookConfig
    checkpoint_schema: ClassVar[type[BaseModel]] = OutlookCursor

    async def health_check(self) -> HealthResult:
        """Verifica que Outlook COM esté disponible sin leer correos. Nunca lanza."""
        now = datetime.now(UTC)
        try:
            pythoncom, win32com = _lazy_com()
        except Exception as e:  # pragma: no cover - depende de pywin32 (Windows)
            return HealthResult(
                status="unhealthy", detail=f"pywin32 no disponible: {e}", checked_at=now
            )
        accounts: list[str] = []
        try:
            pythoncom.CoInitialize()
            app = win32com.Dispatch("Outlook.Application")
            ns = app.GetNamespace("MAPI")
            accounts = [acc.SmtpAddress for acc in ns.Accounts]
        except Exception as e:  # pragma: no cover - depende de Outlook (Windows)
            return HealthResult(
                status="unhealthy",
                detail=f"Outlook COM no disponible: {type(e).__name__}: {e}",
                checked_at=now,
            )
        finally:
            with suppress(Exception):
                pythoncom.CoUninitialize()
        if self.account and self.account not in accounts:
            return HealthResult(
                status="unhealthy",
                detail=f"cuenta {self.account!r} no está en Outlook (disponibles: {accounts})",
                checked_at=now,
            )
        return HealthResult(
            status="healthy", detail=f"outlook ok ({len(accounts)} cuenta(s))", checked_at=now
        )

    def fetch(self, checkpoint: OutlookCursor) -> Iterable[SourceRecord]:
        log = get_logger("memex_local.outlook").bind(account=self.account or "default")
        pythoncom, win32com = _lazy_com()
        pythoncom.CoInitialize()
        try:
            app = win32com.Dispatch("Outlook.Application")
            ns = app.GetNamespace("MAPI")
            propias = {
                str(acc.SmtpAddress).strip().lower() for acc in ns.Accounts if acc.SmtpAddress
            }
            # La bandeja de entrada Y Enviados: sin lo que la persona contestó, memex no puede
            # saber si un correo de la universidad ya tuvo respuesta.
            for kind in ("inbox", "sent"):
                folder = self._resolve_folder(
                    ns, OL_FOLDER_INBOX if kind == "inbox" else OL_FOLDER_SENT_MAIL
                )
                if kind == "sent":
                    self.sent_folder_name = str(folder.Name)
                yield from self._fetch_folder(folder, kind, checkpoint, propias, log)
        finally:
            with suppress(Exception):
                pythoncom.CoUninitialize()

    def _fetch_folder(
        self,
        folder: Any,
        kind: str,
        checkpoint: OutlookCursor,
        propias: set[str],
        log: Any,
    ) -> Iterable[SourceRecord]:
        since = self._compute_since(
            checkpoint.last_received_at if kind == "inbox" else checkpoint.last_sent_at
        )
        backfill = self.backfill_since is not None
        until = self.backfill_until
        campo = "[ReceivedTime]" if kind == "inbox" else "[SentOn]"
        log.info(
            "outlook.fetch_start",
            folder=kind,
            since=since.isoformat(),
            until=until.isoformat() if until else None,
            backfill=backfill,
            max_items=self.max_items_per_run,
        )
        items = folder.Items
        try:
            items.Sort(campo, False)  # ascending
        except Exception as e:
            log.warning("outlook.sort_failed", folder=kind, error=str(e))

        count = 0
        skipped_old = 0
        skipped_new = 0
        for item in items:
            # En backfill rendimos TODA la ventana (sin cap por-corrida); en incremental, cap.
            if not backfill and count >= self.max_items_per_run:
                break
            if _safe_get(item, "Class") != OL_MAIL_ITEM_CLASS:
                continue
            # Filtramos por la hora ANTES de construir el record (leer el body por COM es caro).
            # Comparamos con la ventana y SKIP fuera de ella — NO break: el orden de `items` no
            # está garantizado (el Sort de COM puede fallar), así que romper truncaría el barrido
            # (fue el bug: 5 en vez de cientos).
            when = _received_dt(item) if kind == "inbox" else _sent_dt(item)
            if when <= since:
                skipped_old += 1
                continue
            if until is not None and when >= until:
                skipped_new += 1
                continue
            try:
                rec = self._to_record(item, folder.Name, sent=kind == "sent", propias=propias)
            except Exception as e:
                log.warning("outlook.item_failed", folder=kind, error=str(e))
                continue
            if rec is None:
                continue
            yield rec
            count += 1
        log.info(
            "outlook.fetch_done",
            folder=kind,
            yielded=count,
            skipped_old=skipped_old,
            skipped_new=skipped_new,
        )

    def _resolve_folder(self, ns: Any, folder_id: int) -> Any:
        if not self.account:
            return ns.GetDefaultFolder(folder_id)
        for acc in ns.Accounts:
            if acc.SmtpAddress == self.account:
                store = acc.DeliveryStore
                if store is not None:
                    return store.GetDefaultFolder(folder_id)
        for store in ns.Stores:
            if store.DisplayName == self.account:
                return store.GetDefaultFolder(folder_id)
        raise RuntimeError(f"outlook account not found: {self.account!r}")

    def _compute_since(self, last: datetime | None) -> datetime:
        # En backfill el piso es la ventana pedida, NO el checkpoint incremental (lo ignora).
        if self.backfill_since is not None:
            return self.backfill_since
        if last is not None:
            dt = last
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC)
        return datetime.now(UTC) - timedelta(days=self.since_days)

    def _to_record(
        self, item: Any, folder_name: str, *, sent: bool = False, propias: set[str] | None = None
    ) -> SourceRecord | None:
        if _safe_get(item, "Class") != OL_MAIL_ITEM_CLASS:
            return None
        msg_id = _safe_prop(item, PR_INTERNET_MESSAGE_ID)
        entry_id = _safe_get(item, "EntryID")
        if not msg_id and not entry_id:
            return None
        external_id = f"outlook:{entry_id}" if entry_id else f"outlook-mid:{msg_id}"

        received = _sent_dt(item) if sent else _received_dt(item)
        raw_headers = _safe_prop(item, PR_TRANSPORT_MESSAGE_HEADERS)
        headers = _parse_headers(raw_headers)
        # `date` del payload = cabecera Date (envío, con offset) como en IMAP; `occurred_at` sigue
        # siendo la recepción (es lo que ordena la ventana y el checkpoint). Lo enviado no tiene
        # cabeceras de transporte: su hora es `SentOn`.
        sent_at = header_date(headers) or received

        from_addr = _resolve_smtp(item)
        from_name = _safe_get(item, "SenderName", "") or ""
        from_obj: Address | None = None
        if from_addr:
            from_obj = Address(email=from_addr, name=from_name or None)
        # Escrito POR la persona: está en Enviados o lo firma una de sus cuentas (igual que IMAP).
        is_self = sent or bool(from_addr and from_addr.strip().lower() in (propias or set()))

        subject = _safe_get(item, "Subject", "") or ""
        to_list, cc_list = recipients(item, headers)

        body, truncated = _body_text(item, self.max_body_bytes)
        adjuntos, media = attachments(
            item, extract=self.extract_media, max_bytes=self.max_attachment_bytes
        )
        size_bytes = int(_safe_get(item, "Size", 0) or 0)

        refs = [r.strip() for r in (headers.get("references") or "").split() if r.strip()]
        in_reply_to = headers.get("in-reply-to")
        if sent and not in_reply_to:
            # Lo enviado no trae cabeceras de transporte: el hilo sale de las propiedades MAPI.
            in_reply_to = _safe_prop(item, PR_IN_REPLY_TO_ID) or None
            refs = refs or [
                r.strip() for r in _safe_prop(item, PR_INTERNET_REFERENCES).split() if r.strip()
            ]

        payload = EmailPayload(
            from_=from_obj,
            to=to_list,
            cc=cc_list,
            is_self=is_self,
            subject=subject,
            date=sent_at,
            message_id=msg_id or None,
            in_reply_to=in_reply_to,
            references=refs,
            list_id=headers.get("list-id"),
            list_unsubscribe=headers.get("list-unsubscribe"),
            precedence=headers.get("precedence"),
            auto_submitted=headers.get("auto-submitted"),
            body_text=body,
            body_truncated=truncated,
            folder=folder_name,
            flags=[],
            size_bytes=size_bytes,
            attachments=adjuntos,
            raw_headers=headers,
        )

        msgid_key = msgid_dedupe_key(msg_id)
        return SourceRecord(
            external_id=external_id,
            occurred_at=received,
            payload=payload.model_dump(mode="json", by_alias=True),
            dedupe_keys=[msgid_key] if msgid_key else [],
            media=media,
        )

    def advance_checkpoint(self, checkpoint: OutlookCursor, last: SourceRecord) -> OutlookCursor:
        # Cada carpeta avanza su propio cursor (el runner pliega sobre TODO el chunk, que puede
        # mezclar las dos).
        enviados = self.sent_folder_name
        if enviados is not None and last.payload.get("folder") == enviados:
            prev = checkpoint.last_sent_at
            if prev is None or last.occurred_at > prev:
                return checkpoint.model_copy(update={"last_sent_at": last.occurred_at})
            return checkpoint
        prev = checkpoint.last_received_at
        if prev is None or last.occurred_at > prev:
            return checkpoint.model_copy(update={"last_received_at": last.occurred_at})
        return checkpoint


def _sent_dt(item: Any, *, local_tz: tzinfo | None = None) -> datetime:
    dt = com_wallclock_to_utc(_safe_get(item, "SentOn"), local_tz=local_tz)
    return dt if dt is not None else _received_dt(item, local_tz=local_tz)
