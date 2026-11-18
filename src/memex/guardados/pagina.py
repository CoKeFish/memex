"""Lo que se saca de un texto compartido y de la página a la que apunta. Sin LLM.

Compartir desde una app manda texto libre: a veces solo el enlace, a veces «Título https://…», a
veces un párrafo con el enlace en medio. De ahí sale el enlace (el primero) y la nota (el resto).
De la página se leen el título, el sitio y la descripción que ella misma declara en su cabecera
(`og:title`, `og:description`, `<title>`): es lo que muestran las vistas previas de un chat.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from memex.logging import get_logger

_log = get_logger("memex.guardados.pagina")

_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
#: Puntuación que suele quedar pegada al final de un enlace dentro de una frase.
_COLA = ".,;:!?)]}»\"'"
#: Parámetros que solo rastrean de dónde vino el clic: el mismo enlace con o sin ellos es el mismo.
_RASTREO = ("utm_", "fbclid", "gclid", "igshid", "mc_cid", "mc_eid", "ref_src", "si")

MAX_BYTES = 600_000
TIMEOUT_S = 10.0
MAX_SALTOS = 5
MAX_TITULO = 300
MAX_DESCRIPCION = 600
_AGENTE = "Mozilla/5.0 (compatible; memex-guardados/1.0)"


@dataclass(frozen=True)
class Compartido:
    """Un texto compartido, partido en su enlace (si trae) y la nota que lo acompaña."""

    url: str | None
    nota: str


@dataclass(frozen=True)
class Pagina:
    titulo: str = ""
    sitio: str = ""
    descripcion: str = ""


def partir(texto: str) -> Compartido:
    """El primer enlace del texto y lo que queda al quitarlo."""
    limpio = texto.strip()
    m = _URL.search(limpio)
    if m is None:
        return Compartido(None, limpio)
    url = m.group(0).rstrip(_COLA)
    nota = (limpio[: m.start()] + limpio[m.start() + len(url) :]).strip()
    return Compartido(url, re.sub(r"[ \t]{2,}", " ", nota))


def clave(url: str) -> str:
    """La forma del enlace con la que se reconoce uno repetido: sin rastreo, sin `www.`, sin
    fragmento, sin barra final y con el dominio en minúsculas."""
    p = urlsplit(url.strip())
    host = (p.hostname or "").lower().removeprefix("www.")
    if p.port and p.port not in (80, 443):
        host = f"{host}:{p.port}"
    query = urlencode(
        [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _es_rastreo(k)]
    )
    return urlunsplit(("", host, p.path.rstrip("/"), query, "")).removeprefix("//")


def _es_rastreo(param: str) -> bool:
    k = param.lower()
    return any(k == r or (r.endswith("_") and k.startswith(r)) for r in _RASTREO)


def sitio_de(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


class _Cabecera(HTMLParser):
    """Junta el `<title>` y las etiquetas `<meta>` de la cabecera; deja de mirar al llegar al
    cuerpo."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title = ""
        self._en_title = False
        self._listo = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._listo:
            return
        if tag == "title":
            self._en_title = True
        elif tag == "body":
            self._listo = True
        elif tag == "meta":
            a = {k.lower(): (v or "") for k, v in attrs}
            nombre = (a.get("property") or a.get("name") or "").lower()
            if nombre and a.get("content") and nombre not in self.meta:
                self.meta[nombre] = a["content"]

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._en_title = False

    def handle_data(self, data: str) -> None:
        if self._en_title and not self._listo:
            self.title += data


def _una_linea(texto: str, tope: int) -> str:
    plano = re.sub(r"\s+", " ", texto).strip()
    return plano if len(plano) <= tope else plano[: tope - 1].rstrip() + "…"


def leer_html(html: str, url: str) -> Pagina:
    """Título, sitio y descripción que la página declara. Lo que falte queda vacío."""
    cab = _Cabecera()
    try:
        cab.feed(html)
    except Exception as e:  # una página rota no tumba el guardado
        _log.warning("guardados.pagina.html_roto", error=str(e)[:200])
    m = cab.meta
    titulo = m.get("og:title") or m.get("twitter:title") or cab.title
    descripcion = m.get("og:description") or m.get("twitter:description") or m.get("description")
    return Pagina(
        titulo=_una_linea(titulo or "", MAX_TITULO),
        sitio=_una_linea(m.get("og:site_name") or sitio_de(url), 120),
        descripcion=_una_linea(descripcion or "", MAX_DESCRIPCION),
    )


def es_publica(url: str) -> bool:
    """¿El enlace apunta a internet? Se niega a leer direcciones de la red propia (el servidor
    abre lo que le manden, y no debe servir de puerta a lo que hay detrás)."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return bool(infos)


def leer(url: str, *, client: httpx.Client | None = None) -> Pagina | None:
    """Abre la página y devuelve lo que declara, o None si no se pudo (caída, pide iniciar
    sesión, no es HTML, dirección no pública)."""
    propio = client is None
    c = client or httpx.Client(timeout=TIMEOUT_S, headers={"User-Agent": _AGENTE})
    try:
        actual = url
        for _ in range(MAX_SALTOS + 1):
            if not es_publica(actual):
                _log.info("guardados.pagina.no_publica", sitio=sitio_de(actual))
                return None
            with c.stream("GET", actual, follow_redirects=False) as r:
                if r.is_redirect and r.headers.get("location"):
                    actual = str(r.url.join(r.headers["location"]))
                    continue
                if r.status_code >= 400:
                    _log.info("guardados.pagina.estado", status=r.status_code, sitio=sitio_de(url))
                    return None
                if "html" not in r.headers.get("content-type", "").lower():
                    return Pagina(sitio=sitio_de(actual))
                cuerpo = bytearray()
                for trozo in r.iter_bytes():
                    cuerpo.extend(trozo)
                    if len(cuerpo) >= MAX_BYTES:
                        break
                html = bytes(cuerpo).decode(r.encoding or "utf-8", errors="replace")
                return leer_html(html, actual)
        return None
    except httpx.HTTPError as e:
        _log.info("guardados.pagina.fallo", error=type(e).__name__, sitio=sitio_de(url))
        return None
    finally:
        if propio:
            c.close()


__all__ = ["Compartido", "Pagina", "clave", "es_publica", "leer", "leer_html", "partir", "sitio_de"]
