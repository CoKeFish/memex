"""¿Un evento queda al alcance del dueño? Sí, si es virtual o si su lugar cae en su zona.

Una convocatoria presencial en otra ciudad u otro país no es algo a lo que la persona pueda ir sin
viajar, así que las superficies de uso diario la dejan aparte. La regla es determinista y solo
afirma «fuera de zona» cuando lo SABE: hace falta un lugar con coordenadas (aunque sea una ciudad),
que el texto no hable de modalidad virtual o híbrida, y que el dueño haya declarado su casa. Sin
alguno de esos datos el evento se queda dentro: es mejor mostrar de más que esconder algo al que sí
podía ir.

Perilla `zona_radio_km` en `module_settings.config` del módulo calendar: hasta qué distancia de la
casa, en línea recta, cuenta como «mi zona». Default `ZONA_RADIO_KM_DEFAULT`.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.geo.client import GeoPoint, haversine_m
from memex.geo.places import fold, is_virtual_location

#: Clave en `module_settings.config` del módulo calendar.
ZONA_RADIO_KM_KEY = "zona_radio_km"
#: Una ciudad y sus alrededores; no alcanza a la ciudad vecina.
ZONA_RADIO_KM_DEFAULT = 100
ZONA_RADIO_KM_MIN = 1
ZONA_RADIO_KM_MAX = 20_000

#: Modalidad mixta: hay sede, pero también se puede asistir a distancia.
_HYBRID_WORDS = frozenset({"hibrido", "hibrida", "hybrid"})


def is_hybrid_location(location: str) -> bool:
    """`True` si el texto del lugar dice que el evento también se puede seguir a distancia."""
    return any(w in _HYBRID_WORDS for w in fold(location).split())


def fuera_de_zona(
    location: str,
    punto: GeoPoint | None,
    casa: GeoPoint | None,
    radio_km: float = ZONA_RADIO_KM_DEFAULT,
) -> bool:
    """`True` solo si el evento es presencial y su lugar queda a más de `radio_km` de la casa.
    Sin coordenadas, sin casa declarada, o virtual/híbrido ⇒ `False` (no se sabe o no hace falta
    ir)."""
    if punto is None or casa is None:
        return False
    if is_virtual_location(location) or is_hybrid_location(location):
        return False
    return haversine_m(casa, punto) > radio_km * 1000


def zona_radio_km(conn: Connection, user_id: int) -> int:
    """El radio de «mi zona» en km. Ausente o ilegible ⇒ `ZONA_RADIO_KM_DEFAULT`."""
    val = conn.execute(
        text(
            "SELECT config->>:k FROM module_settings "
            "WHERE user_id = :uid AND module_slug = 'calendar'"
        ),
        {"k": ZONA_RADIO_KM_KEY, "uid": user_id},
    ).scalar()
    try:
        km = int(str(val))
    except ValueError:
        return ZONA_RADIO_KM_DEFAULT
    return km if ZONA_RADIO_KM_MIN <= km <= ZONA_RADIO_KM_MAX else ZONA_RADIO_KM_DEFAULT


def set_zona_radio_km(conn: Connection, user_id: int, km: int) -> None:
    """Upsert de la perilla; el merge (`||`) preserva las demás claves y no toca `enabled`."""
    if not ZONA_RADIO_KM_MIN <= km <= ZONA_RADIO_KM_MAX:
        raise ValueError(
            f"zona_radio_km debe estar entre {ZONA_RADIO_KM_MIN} y {ZONA_RADIO_KM_MAX}"
        )
    conn.execute(
        text(
            """
            INSERT INTO module_settings (user_id, module_slug, config)
            VALUES (:uid, 'calendar', jsonb_build_object(CAST(:k AS text), CAST(:v AS integer)))
            ON CONFLICT (user_id, module_slug) DO UPDATE
              SET config = module_settings.config || EXCLUDED.config
            """
        ),
        {"uid": user_id, "k": ZONA_RADIO_KM_KEY, "v": km},
    )
