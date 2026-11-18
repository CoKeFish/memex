"""`CalendarEventItem` — la forma de un evento/fecha extraído (extraction_schema de calendar).

Extiende `ExtractionItem` (atribución `source_inbox_ids` + `evidence`) con los campos de un
evento. `extra="forbid"`: un campo que el LLM invente fuera de este shape invalida el item
(se descarta + loguea) — mitigación de alucinación (ADR-015 §10).

Fecha/hora NAIVE (sin timezone) a propósito (ver migración 0010): `starts_on` es el ancla
(siempre presente); `start_time None` ⇒ sin hora específica. `ends_on` cubre eventos multi-día.
Lo naive se interpreta como hora LOCAL del usuario; si el mensaje dice la zona (`tz`, p.ej. una
reunión «15:00 UTC»), el módulo la convierte a hora local ANTES de guardar (`memex.core.localtime`).

`commitment` (estado, 2026-09-09; antes `kind` 2026-09-05): `confirmado` | `provisional` son eventos
DE la persona (cita, clase, examen, vuelo, reunión a la que la invitan o se inscribió); `anuncio` =
convocatoria o evento ABIERTO con fecha que el mensaje anuncia (hackathon, conferencia, plazo de
inscripción, lanzamiento) aunque la persona no participe todavía. Los anuncios SÍ se extraen: un
correo relevante por un interés («hackathones») debe dejar su fecha en el mapa. Criterio general.
"""

from __future__ import annotations

from datetime import date, time

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from memex.core.localtime import normalize_tz
from memex.modules.calendar.commitment import ANUNCIO, normalize_level
from memex.modules.calendar.itinerario import PasoItinerario
from memex.modules.calendar.recurrence import (
    RecurrenceError,
    RecurrenceSpec,
    normalize_day,
    normalize_freq,
    to_rrule,
)
from memex.modules.contract import ExtractionItem

# --- `cambio`: qué hace el mensaje con el evento respecto de lo ya comunicado (2026-10-14) ----- #
NUEVO = "nuevo"
REPROGRAMADO = "reprogramado"
CANCELADO = "cancelado"
CAMBIOS: frozenset[str] = frozenset({NUEVO, REPROGRAMADO, CANCELADO})
_CAMBIO_SYNONYMS: dict[str, str] = {
    "cancelled": CANCELADO,
    "canceled": CANCELADO,
    "cancelada": CANCELADO,
    "anulado": CANCELADO,
    "anulada": CANCELADO,
    "cancelacion": CANCELADO,
    "cancelación": CANCELADO,
    "vencido": CANCELADO,
    "vencida": CANCELADO,
    "reprogramada": REPROGRAMADO,
    "rescheduled": REPROGRAMADO,
    "updated": REPROGRAMADO,
    "update": REPROGRAMADO,
    "actualizado": REPROGRAMADO,
    "actualizada": REPROGRAMADO,
    "actualizacion": REPROGRAMADO,
    "actualización": REPROGRAMADO,
    "cambio": REPROGRAMADO,
    "cambiado": REPROGRAMADO,
    "modificado": REPROGRAMADO,
    "reemplaza": REPROGRAMADO,
    "reemplazo": REPROGRAMADO,
    "changed": REPROGRAMADO,
    "new": NUEVO,
}
#: Una referencia útil para buscar en otros mensajes: ni una palabra suelta ni un número de dos
#: cifras. Seis caracteres, o cinco si uno es dígito («A1B2C»).
_REF_MIN = 5
#: Fecha de un item `cancelado` cuyo texto no trae la fecha del evento: no se guarda como evento,
#: solo ubica qué cancela (por referencia o hilo), así que no hace falta inventarle un día.
SIN_FECHA = date(1, 1, 1)


def normalize_cambio(v: object) -> str:
    s = str(v or "").strip().lower()
    if s in CAMBIOS:
        return s
    return _CAMBIO_SYNONYMS.get(s, NUEVO)


def normalize_referencia(v: object) -> str | None:
    s = " ".join(str(v or "").split()).strip(" .,;:#")
    if not s or s.lower() in ("null", "none", "n/a"):
        return None
    if len(s) > 64 or len(s) < _REF_MIN or (len(s) == _REF_MIN and not any(c.isdigit() for c in s)):
        return None
    return s


def normalize_referencias(v: object) -> tuple[str, ...]:
    """Uno o varios códigos (string, lista, o separados por coma) → tupla sin repetidos."""
    raw: list[object]
    if v is None:
        return ()
    if isinstance(v, (list, tuple)):
        raw = list(v)
    else:
        raw = [p for p in str(v).replace(";", ",").split(",")] if "," in str(v) else [v]
    out: list[str] = []
    for item in raw:
        ref = normalize_referencia(item)
        if ref and ref.casefold() not in {o.casefold() for o in out}:
            out.append(ref)
    return tuple(out)


class RecurrenceItem(BaseModel):
    """Regla de recurrencia que devuelve el extractor («clases de lunes a viernes hasta el 25»):
    `freq` daily|weekly|monthly|yearly, `byday` días (códigos MO..SU o nombres en español),
    `until` última fecha (opcional), `count` cantidad (opcional), `interval` cada N. Sin `until` ni
    `count` = serie SIN FIN. Se persiste como RRULE (RFC 5545), igual que Google."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    freq: str
    byday: tuple[str, ...] = ()
    until: date | None = None
    count: int | None = None
    interval: int = 1

    @field_validator("freq", mode="before")
    @classmethod
    def _norm_freq(cls, v: object) -> str:
        return normalize_freq(str(v or ""))

    @field_validator("byday", mode="before")
    @classmethod
    def _norm_days(cls, v: object) -> tuple[str, ...]:
        if v is None or v == "":
            return ()
        raw = v if isinstance(v, (list, tuple)) else str(v).replace(";", ",").split(",")
        out: list[str] = []
        for d in raw:
            code = normalize_day(str(d))
            if code not in out:
                out.append(code)
        return tuple(out)

    @field_validator("count", mode="before")
    @classmethod
    def _norm_count(cls, v: object) -> int | None:
        if v in (None, "", 0):
            return None
        return int(str(v))

    def to_spec(self) -> RecurrenceSpec:
        # until y count juntos: gana until (un fin explícito es más confiable que una cuenta).
        return RecurrenceSpec(
            freq=normalize_freq(self.freq),
            interval=max(1, int(self.interval or 1)),
            byday=self.byday,
            until=self.until,
            count=None if self.until is not None else self.count,
        )


class CalendarEventItem(ExtractionItem):
    """Un evento: título + fecha (+ hora/fin/lugar opcionales) (+ recurrencia opcional)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    starts_on: date
    ends_on: date | None = None
    start_time: time | None = None
    end_time: time | None = None
    #: Zona de la hora de INICIO (normalizada: `UTC`|`±HH:MM`|IANA): la que dice el mensaje o, si el
    #: evento es fuera de Colombia, la IANA del lugar donde empieza. None = hora local del usuario.
    tz: str | None = None
    #: Zona de la hora de FIN cuando es otra (un vuelo o un bus que llega a otra zona). None = `tz`.
    end_tz: str | None = None
    #: Lo que dice el mensaje en la hora del LUGAR (la pone `_to_local` al convertir; no el modelo):
    #: `{"tz", "inicio", "dia_inicio", "end_tz", "fin", "dia_fin"}`. La agenda la muestra así.
    hora_local: dict[str, str] | None = None
    location: str = ""
    description: str = ""
    #: El minuto a minuto DEL evento (ver `itinerario.py`): las actividades con hora de un día de
    #: programa van acá, no como eventos aparte. Vacío = el mensaje no da programa.
    itinerario: tuple[PasoItinerario, ...] = ()
    #: Regla de recurrencia (opcional). Si viene, `starts_on` es la PRIMERA ocurrencia y el evento
    #: se guarda como MAESTRO; las ocurrencias se expanden al leer (estilo Google Calendar).
    recurrence: RecurrenceItem | None = None
    #: Estado del evento para la persona, leído del TEXTO: confirmado (inscrita/pagó/confirmó),
    #: provisional (le hablan como participante) o anuncio (convocatoria abierta).
    #: Ver `commitment.py`. Faltante o raro → anuncio (no se descarta el evento).
    commitment: str = ANUNCIO
    commitment_evidence: str = ""
    #: Qué hace ESTE mensaje con el evento respecto de lo ya comunicado antes (ver `cambios.py`):
    #: `nuevo` (default), `reprogramado` (reemplaza una versión anterior del mismo compromiso: los
    #: datos de este item son los nuevos) o `cancelado` (el compromiso ya no va: el item NO se
    #: guarda, solo ubica lo que cancela). Raro o faltante → nuevo.
    cambio: str = NUEVO
    #: Códigos que identifican el MISMO compromiso en otros mensajes (localizador, nº de reserva,
    #: de confirmación, de cita o de orden), tal cual aparecen; TODOS los del mensaje (si un
    #: número cambió, el nuevo y el viejo). Es lo que permite encontrar la versión anterior cuando
    #: `cambio` no es `nuevo`. Acepta `referencia` (uno solo) por compatibilidad.
    referencias: tuple[str, ...] = Field(
        default=(), validation_alias=AliasChoices("referencias", "referencia")
    )

    @property
    def dated(self) -> bool:
        """False solo en un `cancelado` cuyo texto no trajo la fecha del evento (`SIN_FECHA`)."""
        return self.starts_on != SIN_FECHA

    @field_validator("commitment", mode="before")
    @classmethod
    def _norm_commitment(cls, v: object) -> str:
        return normalize_level(v)

    @field_validator("cambio", mode="before")
    @classmethod
    def _norm_cambio(cls, v: object) -> str:
        return normalize_cambio(v)

    @field_validator("referencias", mode="before")
    @classmethod
    def _norm_referencias(cls, v: object) -> tuple[str, ...]:
        return normalize_referencias(v)

    @model_validator(mode="before")
    @classmethod
    def _cancelado_sin_fecha(cls, data: object) -> object:
        """Un `cancelado` puede venir sin fecha (el aviso de cancelación rara vez la repite): no se
        descarta el item, lleva `SIN_FECHA`. Cualquier otro cambio sin fecha sigue siendo
        inválido."""
        if (
            isinstance(data, dict)
            and normalize_cambio(data.get("cambio")) == CANCELADO
            and data.get("starts_on") in (None, "", "null")
        ):
            return {**data, "starts_on": SIN_FECHA.isoformat()}
        return data

    @field_validator("recurrence", mode="before")
    @classmethod
    def _norm_recurrence(cls, v: object) -> object:
        """Regla inválida o vacía → sin recurrencia (no se descarta el evento por eso)."""
        if v in (None, "", {}, []):
            return None
        if isinstance(v, dict):
            try:
                return RecurrenceItem.model_validate(v)
            except (RecurrenceError, ValueError):
                return None
        return v

    @model_validator(mode="before")
    @classmethod
    def _series_has_no_range(cls, data: object) -> object:
        """En una serie el rango lo describe la regla: `ends_on` es el fin de CADA ocurrencia, y
        el modelo lo llenaba con el último día del curso aunque el prompt lo prohíbe (cada clase
        salía a Google durando semanas). Se descarta el campo, no el evento: el fin ya está en
        `until`."""
        if (
            isinstance(data, dict)
            and data.get("recurrence") not in (None, "", {}, [])
            and data.get("ends_on") is not None
        ):
            return {**data, "ends_on": None}
        return data

    def recurrence_lines(self) -> tuple[str, ...]:
        """Las líneas RFC 5545 a persistir (vacío si el evento es único)."""
        if self.recurrence is None:
            return ()
        try:
            return (to_rrule(self.recurrence.to_spec()),)
        except RecurrenceError:
            return ()

    @field_validator("tz", "end_tz", mode="before")
    @classmethod
    def _normalize_tz(cls, v: object) -> str | None:
        """Zona no reconocible → None (se asume local; no se descarta el evento)."""
        return normalize_tz(v)
