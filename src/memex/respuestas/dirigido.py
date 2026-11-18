"""¿El mensaje es PARA la persona? (puro, sin DB ni LLM).

Directo: un correo donde está en Para, o un chat privado. Indirecto: un correo donde está en CC, o
en un grupo un mensaje que le responde a ella o la nombra. Un envío a muchos (la circular de la
carrera, el correo a todos los huéspedes) se evalúa aparte, como `grupo`: a veces le pide a cada
uno algo suyo (el consentimiento firmado, los datos del pasaporte). Boletines, avisos automáticos y
la charla de un grupo entre otros no son para ella y no se evalúan: así no se paga un modelo por
cada mensaje de un grupo de 300 personas.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

#: Destinatarios en Para a partir de los cuales un correo es un envío a un grupo (`grupo`).
MAX_PARA = 8

_REMITENTE_AUTOMATICO = re.compile(
    r"(^|[._+-])(no-?reply|noreply|do-?not-?reply|notifications?|notificaciones|mailer-daemon|"
    r"postmaster|bounce|alertas?|alerts?|news(letter)?|marketing|promo(ciones)?|info)([._+-]|@)",
    re.I,
)
#: Buzones de avisos transaccionales (recibos, confirmaciones, citas): escriben, no conversan. Una
#: respuesta de una persona desde uno de ellos («Re: …» de soporte) sí cuenta.
_REMITENTE_TRANSACCIONAL = re.compile(
    r"^(receipts?|invoices?|statements?|billing|facturas?\w*|facturacion|notificacion\w*|"
    r"confirmations?|bookings?|reservas|ventaonline|events|calendar|failed-payments|micita|"
    r"support|soporte|accounts?|security|seguridad)([._+-]|@)",
    re.I,
)
_PRECEDENCIA_MASIVA = {"bulk", "list", "junk"}
#: Correos de un mismo remitente en la ventana a partir de los cuales, si la persona nunca le
#: escribió, es un envío en serie (la oficina de comunicaciones, la dirección de carrera): `grupo`.
FRECUENTE = 4


@dataclass(frozen=True)
class Persona:
    """Cómo se reconoce a la persona en cada canal (sale de lo que ella misma escribió)."""

    correos: frozenset[str] = frozenset()
    #: Nombres de pila con los que la llaman en un grupo («Mateo»): palabras completas.
    nombres: frozenset[str] = frozenset()
    usuarios: frozenset[str] = frozenset()  # @usuario de Telegram, sin la arroba
    #: ids de los mensajes que escribió la persona, por chat: para saber si le responden a ella.
    mensajes_propios: Mapping[str, frozenset[str]] = field(default_factory=dict)
    #: Remitentes que le escriben seguido y a los que ella nunca escribió (ver `FRECUENTE`).
    remitentes_en_serie: frozenset[str] = frozenset()

    def es_suyo(self, correo: str | None) -> bool:
        return bool(correo) and str(correo).strip().lower() in self.correos


def _correos(addrs: Any) -> list[str]:
    out: list[str] = []
    for a in addrs or []:
        if isinstance(a, Mapping) and a.get("email"):
            out.append(str(a["email"]).strip().lower())
        elif isinstance(a, str) and "@" in a:
            out.append(a.strip().lower())
    return out


def es_masivo(payload: Mapping[str, Any]) -> bool:
    """Un correo de lista, boletín o aviso automático: no espera respuesta de nadie."""
    if payload.get("list_id") or payload.get("list_unsubscribe"):
        return True
    auto = str(payload.get("auto_submitted") or "").strip().lower()
    if auto and auto != "no":
        return True
    if str(payload.get("precedence") or "").strip().lower() in _PRECEDENCIA_MASIVA:
        return True
    frm = payload.get("from")
    correo = str(frm.get("email") or "") if isinstance(frm, Mapping) else str(frm or "")
    correo = correo.strip().lower()
    if _REMITENTE_AUTOMATICO.search(correo):
        return True
    respuesta = re.match(r"\s*(re|aw|rv|res)\s*:", str(payload.get("subject") or ""), re.I)
    return bool(_REMITENTE_TRANSACCIONAL.search(correo)) and not respuesta


def via_correo(payload: Mapping[str, Any], persona: Persona) -> str | None:
    """`directo` (en Para), `copia` (en CC), `oculta` (en CCO: el hostel que manda la ficha de
    registro), `grupo` (a muchos en Para, o de un remitente que escribe en serie) o None (no es
    para la persona)."""
    if payload.get("is_self"):
        return None
    frm = payload.get("from")
    remitente = str(frm.get("email") or "").strip().lower() if isinstance(frm, Mapping) else ""
    if persona.es_suyo(remitente) or es_masivo(payload):
        return None
    en_serie = remitente in persona.remitentes_en_serie
    para = _correos(payload.get("to"))
    cc = _correos(payload.get("cc"))
    if any(persona.es_suyo(c) for c in para):
        return "grupo" if en_serie or len(para) > MAX_PARA else "directo"
    if any(persona.es_suyo(c) for c in cc):
        return "grupo" if en_serie else "copia"
    if not para and not cc:
        # Nadie visible en Para ni CC: le llegó en CCO. Una circular de la universidad también
        # llega así, pero esa escribe en serie.
        return "grupo" if en_serie else "oculta"
    return None


def nombra_a_la_persona(texto: str, persona: Persona) -> bool:
    t = texto or ""
    for u in persona.usuarios:
        if re.search(rf"@{re.escape(u)}\b", t, re.I):
            return True
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", t, re.I) for n in persona.nombres)


def via_chat(payload: Mapping[str, Any], persona: Persona) -> str | None:
    """`privado`, `respuesta` (en un grupo, le contesta a un mensaje suyo), `mencion` o None."""
    sender = payload.get("sender")
    if not isinstance(sender, Mapping) or sender.get("is_self") or sender.get("is_bot"):
        return None
    kind = str(payload.get("chat_kind") or "")
    if kind in ("user", "private"):
        return "privado"
    reply = payload.get("reply_to_message_id")
    propios = persona.mensajes_propios.get(str(payload.get("chat_id")), frozenset())
    if reply is not None and str(reply) in propios:
        return "respuesta"
    texto = " ".join(str(payload.get(k) or "") for k in ("text", "media_caption"))
    if nombra_a_la_persona(texto, persona):
        return "mencion"
    return None


def nombres_de_pila(display_names: Iterable[str]) -> frozenset[str]:
    """«Mateo Rivera», «Mateo» → {"Mateo"}: el primer nombre, si tiene al menos 4 letras (un
    «Ana» o «Leo» aparece en cualquier frase y daría menciones falsas)."""
    out: set[str] = set()
    for dn in display_names:
        partes = re.findall(r"[^\W\d_]+", dn or "")
        if partes and len(partes[0]) >= 4:
            out.add(partes[0])
    return frozenset(out)
