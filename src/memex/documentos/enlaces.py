"""Los enlaces que sirven de un texto: el de la reunión, la página del evento, el formulario de
inscripción, la entrada, el grupo: lo que se busca al abrir algo, sin tener que leer el mensaje.

Determinista y sin red: se leen del texto, se clasifican por el sitio al que apuntan y se les deja
al lado lo que el mensaje decía justo antes («Inscríbete aquí»). Un correo trae además mucho que no
sirve (imágenes, darse de baja, redes del pie, «ver en el navegador»): eso se descarta.

Un boletín anuncia varias cosas, cada una con su enlace. Cuando un mensaje trae más enlaces útiles
que `MAX_DIRECTOS`, solo se dan los que quedan junto a la mención de lo que se busca (`titulo`); si
no se encuentra la mención, ninguno: es mejor no ofrecer un enlace que ofrecer el de otro evento.
El mensaje entero se sigue pudiendo leer, con sus enlaces.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

#: Más enlaces útiles que estos en un solo mensaje = boletín: solo valen los de junto a la mención.
MAX_DIRECTOS = 6
#: Cuántos se dan como mucho de un mensaje.
MAX_POR_MENSAJE = 6
#: En un boletín: hasta dónde, después de la mención, un enlace sigue siendo «el de eso».
VENTANA = 500
MAX_CERCA = 2
#: Un enlace sin nada escrito antes y con una dirección más larga que esto no dice a dónde lleva.
MAX_OPACO = 60

#: Sitios que se escriben sin «https://» («meet.google.com/abc-defg-hij» en el lugar del evento).
_SIN_ESQUEMA = (
    r"meet\.google\.com|(?:[\w-]+\.)?zoom\.us|teams\.microsoft\.com|teams\.live\.com"
    r"|lu\.ma|luma\.com|chat\.whatsapp\.com|forms\.gle|t\.me|discord\.gg"
)
_FIN = r"[^\s<>\"'\]\)]+"
_URL = re.compile(rf"https?://{_FIN}|(?<![\w/@.:-])(?:{_SIN_ESQUEMA})/{_FIN}", re.IGNORECASE)

_LUMA = frozenset({"luma.com", "lu.ma"})
_REUNION = frozenset(
    {"meet.google.com", "teams.microsoft.com", "teams.live.com", "meet.jit.si", "whereby.com"}
)
_PAGINA = frozenset({"meetup.com", "gevme.com"})
_FORMULARIO = frozenset(
    {
        "forms.gle",
        "forms.office.com",
        "forms.cloud.microsoft",
        "forms.clickup.com",
        "tally.so",
    }
)
_GRUPO = frozenset({"chat.whatsapp.com", "t.me", "telegram.me", "discord.gg"})
_TRANSMISION = frozenset({"youtu.be", "twitch.tv", "kick.com"})
_REDES = frozenset(
    {
        "instagram.com",
        "facebook.com",
        "fb.com",
        "x.com",
        "twitter.com",
        "tiktok.com",
        "linkedin.com",
        "threads.net",
    }
)
_RUIDO = frozenset(
    {
        "media.beehiiv.com",
        "hp.beehiiv.com",
        "apps.apple.com",
        "itunes.apple.com",
        "play.google.com",
        "fonts.googleapis.com",
        "w3.org",
        "schema.org",
    }
)
_IMAGEN = re.compile(r"\.(?:png|jpe?g|gif|webp|svg|ico|css|js)$", re.IGNORECASE)
#: Lo que el texto dice junto a un enlace que no sirve para actuar.
_ETIQUETA_RUIDO = re.compile(
    r"unsubscribe|darse de baja|darte de baja|cancelar (?:la |tu )?suscrip|preferenc"
    r"|view (?:it |this email )?in (?:your |a )?browser|read online|ver en (?:el|tu) navegador"
    r"|privacy|privacidad|terms of|terminos|politica de"
    r"|\blogo\b|\bicono\b|descripcion generada|powered by",
    re.IGNORECASE,
)
_ETIQUETA_RED = re.compile(
    r"^(?:facebook|instagram|tiktok|x|twitter|linkedin|youtube|threads|whatsapp)$", re.IGNORECASE
)
_ETIQUETA_INSCRIPCION = re.compile(
    r"inscrib|inscrip|registr|regist|rsvp|aparta tu lugar|reserva tu (?:lugar|cupo)|sign up|apply"
    r"|aplica|postul",
    re.IGNORECASE,
)
#: Parámetros que no cambian a dónde lleva el enlace (rastreo, sesión).
_PARAM_RUIDO = frozenset({"pk", "authuser", "hs", "fbclid", "gclid", "mc_cid", "mc_eid", "rpxt"})
_SEPARADOR = re.compile(r"[.!?|·•]\s+|\s/\s")
_CON_PALABRA = re.compile(r"[^\W\d_]{3,}")
#: Lo que hay entre un enlace escrito a la vista y su destino real: «ejemplo.org/x <https://…>».
_ENVOLTURA = re.compile(r"\s{0,2}[<(\[]\s?")
_BORDE = " \t<>([{}:;,-\u2013\u2014*_~\"'«»→"

#: De más útil a menos: el orden en que se ofrecen.
ORDEN = (
    "reunion",
    "transmision",
    "entrada",
    "pagina",
    "inscripcion",
    "grupo",
    "otro",
    "sitio",
    "red",
)


@dataclass(frozen=True)
class Enlace:
    url: str
    #: `reunion` (entrar a la videollamada), `transmision` (verlo en vivo), `entrada` (mi
    #: tiquete), `pagina` (la del evento), `inscripcion` (formulario), `grupo` (chat o canal),
    #: `otro`, `sitio` (la portada de una web), `red` (perfil de una red social).
    tipo: str
    #: Lo que el texto decía justo antes («Inscríbete aquí»); vacío si no decía nada.
    etiqueta: str
    host: str
    #: Igual para dos escrituras del mismo enlace (con o sin rastreo): sirve para no repetir.
    clave: str
    pos: int

    def dict(self) -> dict[str, str]:
        return {
            "url": self.url,
            "tipo": self.tipo,
            "etiqueta": self.etiqueta,
            "host": self.host,
            "clave": self.clave,
        }


def _plano(s: str) -> str:
    """Minúsculas y sin acentos, carácter a carácter: las posiciones no se mueven."""
    return "".join(unicodedata.normalize("NFKD", ch)[0].lower() for ch in s)


def _desenvolver(url: str) -> str:
    """El destino real de un enlace reescrito por el correo (Outlook, redirección de Google)."""
    s = urlsplit(url)
    host = s.netloc.lower()
    if host.endswith("safelinks.protection.outlook.com") or (
        host in {"www.google.com", "google.com"} and s.path == "/url"
    ):
        for k, v in parse_qsl(s.query):
            if k in {"url", "q"} and v.startswith("http"):
                return unquote(v) if "%3A" in v[:12] else v
    return url


def _clave(host: str, path: str, query: str) -> str:
    path = path.rstrip("/")
    if host == "meet.google.com":  # «/meet/abc-defg-hij» y «/abc-defg-hij» son la misma sala
        path = "/" + path.rsplit("/", 1)[-1]
    if host.endswith("zoom.us"):  # la sala es el número; «?pwd=…» solo es su contraseña
        query = ""
    q = [(k, v) for k, v in parse_qsl(query) if not k.startswith("utm_") and k not in _PARAM_RUIDO]
    return f"{host}{path}" + (f"?{urlencode(q)}" if q else "")


def _tipo(host: str, path: str, query: str, etiqueta: str) -> str:
    p = path.lower()
    if host in _LUMA:
        if p.startswith("/join/"):
            return "reunion"
        if p.startswith("/e/ticket"):
            return "entrada"
        return "pagina"
    if host in _REUNION or host.endswith(("zoom.us", "webex.com")):
        return "reunion"
    if host in _TRANSMISION or (
        host in {"youtube.com", "m.youtube.com"} and p.startswith(("/live", "/watch"))
    ):
        return "transmision"
    if host in _PAGINA or host.startswith("eventbrite.") or ".eventbrite." in host:
        return "pagina"
    if host == "facebook.com" and p.startswith("/events/"):
        return "pagina"
    if (
        host in _FORMULARIO
        or host.endswith("typeform.com")
        or (host == "docs.google.com" and p.startswith("/forms"))
    ):
        return "inscripcion"
    if (
        host in _GRUPO
        or (host == "discord.com" and p.startswith("/invite"))
        or (host == "whatsapp.com" and p.startswith("/channel"))
    ):
        return "grupo"
    if host in _REDES or _ETIQUETA_RED.match(etiqueta):
        return "red"
    if host in {"youtube.com", "m.youtube.com"} and p.startswith(
        ("/@", "/channel", "/c/", "/user")
    ):
        return "red"
    if _ETIQUETA_INSCRIPCION.search(_plano(etiqueta)):
        return "inscripcion"
    return "sitio" if p in {"", "/"} and not query else "otro"


def _es_ruido(host: str, path: str, etiqueta: str) -> bool:
    p = path.lower()
    if host in _RUIDO or host.endswith("beehiivstatus.com") or _IMAGEN.search(p):
        return True
    if host in _LUMA and p in {"/ios", "/android"}:
        return True
    if host == "calendar.google.com" and p.startswith("/calendar/render"):
        return True  # «añadir a mi calendario»: memex ya lo tiene
    if host == "link.mail.beehiiv.com" and p.startswith("/v2/o/"):
        return True  # la marca de «abierto», no un destino
    if "unsubscribe" in p or host.endswith("list-manage.com"):
        return True
    return bool(_ETIQUETA_RUIDO.search(_plano(etiqueta)))


def _limpia(s: str) -> str:
    s = _SEPARADOR.split(s.strip())[-1]
    s = re.sub(r"^[^\w¿¡]+", "", s.strip(_BORDE))
    s = re.sub(r"[^\w)!?]+$", "", s)
    # Una dirección de correo o un renglón sin palabras («5:30 PM») no dicen qué es el enlace.
    if "@" in s or not _CON_PALABRA.search(s):
        return ""
    return s[:60].strip()


def _etiqueta(texto: str, ini: int) -> str:
    """Lo que el texto decía justo antes del enlace: en su renglón o, si viene solo, en el de
    arriba."""
    linea = texto.rfind("\n", 0, ini) + 1
    lab = _limpia(_URL.sub(" ", texto[linea:ini]))
    if lab:
        return lab
    arriba = texto[:linea].rstrip()
    cand = arriba[arriba.rfind("\n") + 1 :]
    if len(cand) <= 90 and not _URL.search(cand):
        return _limpia(cand)
    return ""


def _todos(texto: str) -> list[Enlace]:
    """Cada aparición de un enlace útil (sin lo que no sirve), en orden; se repiten."""
    out: list[Enlace] = []
    fin_anterior = -1
    for m in _URL.finditer(texto):
        # Un correo escribe el enlace a la vista y, pegado entre «< >», a dónde lleva de verdad
        # (casi siempre una redirección de rastreo, ilegible). Es el mismo destino: vale el visible.
        repetido = fin_anterior >= 0 and _ENVOLTURA.fullmatch(texto, fin_anterior, m.start())
        fin_anterior = m.end()
        if repetido:
            continue
        crudo = m.group(0).rstrip(".,;:!?*_~")
        url = _desenvolver(crudo if crudo.lower().startswith("http") else f"https://{crudo}")
        s = urlsplit(url)
        host = s.netloc.lower().removeprefix("www.")
        if not host or "." not in host:
            continue
        etiqueta = _etiqueta(texto, m.start())
        if _es_ruido(host, s.path, etiqueta):
            continue
        tipo = _tipo(host, s.path, s.query, etiqueta)
        if tipo == "otro" and not etiqueta and len(s.path) + len(s.query) > MAX_OPACO:
            continue  # sin nombre y con una dirección ilegible (rastreo): no se puede ofrecer
        out.append(Enlace(url, tipo, etiqueta, host, _clave(host, s.path, s.query), m.start()))
    return out


def _sin_repetir(items: list[Enlace]) -> list[Enlace]:
    """Uno por destino. Entre dos escrituras del mismo, el nombre de la que lo trae y la dirección
    más completa (la del Zoom con su contraseña, la de la página con la llave de quien entra)."""
    por_clave: dict[str, Enlace] = {}
    for e in items:
        previo = por_clave.get(e.clave)
        if previo is None:
            por_clave[e.clave] = e
            continue
        base = e if not previo.etiqueta and e.etiqueta else previo
        url = e.url if len(e.url) > len(previo.url) else previo.url
        por_clave[e.clave] = Enlace(
            url, base.tipo, base.etiqueta, base.host, base.clave, previo.pos
        )
    out = sorted(por_clave.values(), key=lambda e: e.pos)
    # Un perfil de una red social solo cuenta si es lo único que hay: en un chat es el enlace; en
    # un correo, el pie.
    return [e for e in out if e.tipo != "red"] or out


def enlaces(texto: str) -> list[Enlace]:
    """Los enlaces útiles del texto, sin repetir y en el orden en que aparecen."""
    return _sin_repetir(_todos(texto))


_VACIAS = frozenset(
    {"para", "sobre", "desde", "hasta", "entre", "with", "from", "this", "that", "your", "and"}
)
_PALABRA = re.compile(r"[a-z0-9]{4,}")


def _menciones(texto: str, titulo: str) -> list[int]:
    """Dónde habla el texto de `titulo`: cada posición de su nombre o, si no viene literal, la del
    renglón (con el siguiente) que junta la mayoría de sus palabras. Vacío si no lo menciona."""
    plano = _plano(texto)
    t = " ".join(_plano(titulo).split())
    if len(t) >= 6:
        literales = [m.start() for m in re.finditer(re.escape(t), plano)]
        if literales:
            return literales
    palabras = {w for w in _PALABRA.findall(t) if w not in _VACIAS}
    if len(palabras) < 2:
        return []
    minimo = max(2, math.ceil(0.6 * len(palabras)))
    mejor: tuple[int, int] | None = None
    ini = 0
    lineas = plano.split("\n")
    for i, linea in enumerate(lineas):
        # El renglón tiene que empezar la mención: uno de relleno no la hereda del siguiente.
        if palabras & set(_PALABRA.findall(linea)):
            trozo = linea + " " + (lineas[i + 1] if i + 1 < len(lineas) else "")
            n = len(palabras & set(_PALABRA.findall(trozo)))
            if n >= minimo and (mejor is None or n > mejor[0]):
                mejor = (n, ini)
        ini += len(linea) + 1
    return [mejor[1]] if mejor else []


def enlaces_de(texto: str, titulo: str | None = None) -> list[Enlace]:
    """Los enlaces de un mensaje que sirven para `titulo` (un evento, una tarea). Con pocos, todos:
    el mensaje habla de eso. Con muchos (un boletín), solo los de junto a su mención."""
    apariciones = _todos(texto)
    todos = _sin_repetir(apariciones)
    if len(todos) <= MAX_DIRECTOS:
        return todos[:MAX_POR_MENSAJE]
    if not titulo:
        return []
    menciones = _menciones(texto, titulo)
    cerca = [e for e in apariciones if any(m <= e.pos <= m + VENTANA for m in menciones)]
    return _sin_repetir(cerca)[:MAX_CERCA]


def ordenar(items: list[Enlace]) -> list[Enlace]:
    """De más útil a menos (la reunión antes que la página, la página antes que el resto)."""
    return sorted(items, key=lambda e: ORDEN.index(e.tipo) if e.tipo in ORDEN else len(ORDEN))
