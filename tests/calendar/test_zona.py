"""«Mi zona»: un evento presencial lejos de la casa del dueño queda `fuera_de_zona`; uno virtual,
híbrido, cercano o sin lugar conocido, no. La regla solo afirma «lejos» cuando lo sabe."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.geo.client import GeoPoint
from memex.modules.calendar.zona import (
    ZONA_RADIO_KM_DEFAULT,
    fuera_de_zona,
    is_hybrid_location,
    set_zona_radio_km,
    zona_radio_km,
)

CASA = GeoPoint(4.65, -74.06)
CERCA = GeoPoint(4.71, -74.03)  # a unos 7 km
VECINA = GeoPoint(6.25, -75.57)  # otra ciudad del país, a unos 240 km
LEJOS = GeoPoint(-16.40, -71.54)  # otro país


def test_presencial_lejos_queda_fuera() -> None:
    assert fuera_de_zona("Universidad del Sur, Ciudad Lejana", LEJOS, CASA) is True
    assert fuera_de_zona("Centro de Convenciones", VECINA, CASA) is True


def test_presencial_cerca_queda_dentro() -> None:
    assert fuera_de_zona("Auditorio Central", CERCA, CASA) is False


def test_virtual_o_hibrido_nunca_queda_fuera() -> None:
    assert fuera_de_zona("Online (videollamada)", LEJOS, CASA) is False
    assert fuera_de_zona("https://reunion.example/abc", LEJOS, CASA) is False
    assert fuera_de_zona("Modalidad híbrida, sede Ciudad Lejana", LEJOS, CASA) is False
    assert fuera_de_zona("Hybrid format", LEJOS, CASA) is False


def test_sin_datos_no_afirma_que_es_lejos() -> None:
    assert fuera_de_zona("Ciudad Lejana", None, CASA) is False  # lugar sin coordenadas
    assert fuera_de_zona("", None, CASA) is False  # sin lugar
    assert fuera_de_zona("Ciudad Lejana", LEJOS, None) is False  # el dueño no declaró su casa


def test_el_radio_decide_hasta_donde_llega_la_zona() -> None:
    assert fuera_de_zona("Centro de Convenciones", VECINA, CASA, radio_km=100) is True
    assert fuera_de_zona("Centro de Convenciones", VECINA, CASA, radio_km=300) is False


def test_hibrido_se_reconoce_sin_acentos_ni_mayusculas() -> None:
    assert is_hybrid_location("Modalidad HÍBRIDA")
    assert is_hybrid_location("hybrid")
    assert not is_hybrid_location("Hotel Híbridos del Valle")
    assert not is_hybrid_location("")


def test_perilla_del_radio_default_set_y_merge() -> None:
    with connection() as conn:
        assert zona_radio_km(conn, 1) == ZONA_RADIO_KM_DEFAULT
        conn.execute(
            text(
                "INSERT INTO module_settings (user_id, module_slug, config) "
                "VALUES (1, 'calendar', '{\"llm_on_past_events\": true}')"
            )
        )
        set_zona_radio_km(conn, 1, 250)
        assert zona_radio_km(conn, 1) == 250
        cfg = conn.execute(
            text(
                "SELECT config FROM module_settings WHERE user_id = 1 AND module_slug = 'calendar'"
            )
        ).scalar_one()
        assert cfg == {"llm_on_past_events": True, "zona_radio_km": 250}
        with pytest.raises(ValueError):
            set_zona_radio_km(conn, 1, 0)


def test_perilla_ilegible_cae_al_default() -> None:
    with connection() as conn:
        conn.execute(
            text(
                "INSERT INTO module_settings (user_id, module_slug, config) "
                "VALUES (1, 'calendar', '{\"zona_radio_km\": \"mucho\"}')"
            )
        )
        assert zona_radio_km(conn, 1) == ZONA_RADIO_KM_DEFAULT
