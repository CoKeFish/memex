"""El identificador de conversación de Gmail (`X-GM-THRID`) de cada correo.

Para qué: «Abrir en Gmail» tiene que abrir ESE correo. Con el `Message-ID` solo se puede armar una
búsqueda (`rfc822msgid:`), que deja una lista de resultados con un renglón; con el hilo de Gmail se
arma la dirección que usa la propia web (`#all/<hilo>`) y el correo se abre de una. Google lo
documenta en sus extensiones de IMAP: el `X-GM-THRID` es el mismo identificador de la web y de la
API, en decimal en vez de hexadecimal. Probado contra una cuenta real el 2026-11-17.

Acá vive solo lo del lado del ingestor (puro, sin base de datos): reconocer un servidor de Gmail
y leer la respuesta de IMAP. Los correos nuevos traen el hilo desde la ingesta (`ImapSource`);
ponérselo a los ya guardados es `memex.gmail_hilos.backfill`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

GMAIL_SERVERS = frozenset({"imap.gmail.com", "imap.googlemail.com"})
#: Clave en `inbox.payload` (y campo de `EmailPayload`): el hilo en hexadecimal, como va en la web.
PAYLOAD_KEY = "gmail_thrid"

_THRID = re.compile(rb"X-GM-THRID (\d+)")
_UID = re.compile(rb"UID (\d+)")


def is_gmail(server: str) -> bool:
    return server.strip().lower() in GMAIL_SERVERS


def parse_thrids(data: Iterable[Any]) -> dict[int, str]:
    """La respuesta de `UID FETCH … (X-GM-THRID)` → {uid: hilo en hex}. Cada renglón viene como
    `b'12 (X-GM-THRID 1311768467294899695 UID 4321)'`; lo que no tenga las dos cosas se ignora."""
    out: dict[int, str] = {}
    for item in data or ():
        linea = item[0] if isinstance(item, tuple) else item
        if not isinstance(linea, bytes | bytearray):
            continue
        thrid, uid = _THRID.search(linea), _UID.search(linea)
        if thrid and uid:
            out[int(uid.group(1))] = format(int(thrid.group(1)), "x")
    return out
