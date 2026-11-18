"""Anclas con alias y marca `coarse` del catálogo (`geo/places.py`), capa «destino» de
desplazamientos. Sin red: provider fake o coordenadas directas."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from memex.db import connection
from memex.geo.client import GeocodeResult, GeoPoint
from memex.geo.places import (
    add_aliases,
    add_anchor,
    find_places_by_name,
    fold,
    get_place,
    is_coarse,
    is_placeholder_location,
    is_virtual_location,
    list_aliases,
    list_anchors,
    list_places,
    match_alias,
    resolve_place,
)
from tests.geo.test_place_catalog import FakeProvider

_PT = GeoPoint(lat=4.6286, lng=-74.0650)
_CAMPUS = GeoPoint(lat=4.6300, lng=-74.0640)


async def _anchor(name: str, *aliases: str, point: GeoPoint = _CAMPUS) -> int:
    with connection() as conn:
        row = await add_anchor(conn, 1, name=name, point=point, aliases=aliases)
    return int(row["id"])


# ----- fold / virtual ---------------------------------------------------------------- #


def test_fold_strips_accents_case_and_punctuation() -> None:
    assert fold("  Edificio de Ingeniería, 2º piso!  ") == "edificio de ingenieria 2o piso"
    assert fold("INGENIERIA") == fold("ingeniería")


@pytest.mark.parametrize(
    ("location", "virtual"),
    [
        ("https://meet.example/abc", True),
        ("Modalidad virtual", True),
        ("Sesión por Zoom", True),
        ("Salón 201, Edificio Norte", False),
        ("", False),
    ],
)
def test_is_virtual_location(location: str, virtual: bool) -> None:
    assert is_virtual_location(location) is virtual


@pytest.mark.parametrize(
    ("location", "placeholder"),
    [
        ("In Person", True),
        ("Por confirmar", True),
        ("TBD", True),
        ("Salón 201", False),
        ("", False),
    ],
)
def test_is_placeholder_location(location: str, placeholder: bool) -> None:
    assert is_placeholder_location(location) is placeholder


# ----- coarse ------------------------------------------------------------------------ #


def test_is_coarse_by_type() -> None:
    assert is_coarse(("locality", "political"))
    assert is_coarse(("country",))
    assert not is_coarse(("street_address",))
    assert not is_coarse(())


@pytest.mark.asyncio
async def test_city_result_is_marked_coarse_in_catalog() -> None:
    fake = FakeProvider(
        {
            "Lima": GeocodeResult(
                point=_PT,
                formatted_address="Lima, Perú",
                provider_place_id="P-LIMA",
                types=("locality", "political"),
            ),
            "Consultorio 302": GeocodeResult(
                point=_PT,
                formatted_address="Cra 7 #40-62",
                provider_place_id="P-C",
                types=("street_address",),
            ),
        }
    )
    with connection() as conn:
        lima = await resolve_place(conn, 1, "Lima", fake)
        cons = await resolve_place(conn, 1, "Consultorio 302", fake)
        assert lima is not None and cons is not None
        lima_rec = get_place(conn, 1, lima)
        cons_rec = get_place(conn, 1, cons)
        listed = {p["name"]: p["coarse"] for p in list_places(conn, 1)}
    assert lima_rec is not None and lima_rec.coarse is True
    assert cons_rec is not None and cons_rec.coarse is False
    assert listed == {"Lima": True, "Consultorio 302": False}


# ----- anclas ------------------------------------------------------------------------ #


@pytest.mark.asyncio
async def test_anchor_from_point_needs_no_provider_and_keeps_aliases() -> None:
    pid = await _anchor("Universidad", "Edificio Norte", "Auditorio Principal")
    with connection() as conn:
        rec = get_place(conn, 1, pid)
        assert rec is not None
        assert rec.source == "ancla"
        assert rec.provider == "manual"
        assert (rec.lat, rec.lng) == (_CAMPUS.lat, _CAMPUS.lng)
        assert rec.coarse is False
        assert list_aliases(conn, 1, pid) == ["Edificio Norte", "Auditorio Principal"]
        assert [a["name"] for a in list_anchors(conn, 1)] == ["Universidad"]


@pytest.mark.asyncio
async def test_anchor_from_address_geocodes_once() -> None:
    fake = FakeProvider(
        {"Calle Falsa 123": GeocodeResult(point=_PT, formatted_address="Calle Falsa 123, Bogotá")}
    )
    with connection() as conn:
        row = await add_anchor(conn, 1, name="Casa", address="Calle Falsa 123", provider=fake)
    assert fake.calls == 1
    assert row["formatted_address"] == "Calle Falsa 123, Bogotá"
    assert row["aliases"] == []


@pytest.mark.asyncio
async def test_anchor_requires_address_or_point() -> None:
    with connection() as conn:
        with pytest.raises(ValueError):
            await add_anchor(conn, 1, name="Casa")
        with pytest.raises(ValueError):  # dirección sin proveedor: no se puede geocodificar
            await add_anchor(conn, 1, name="Casa", address="Calle Falsa 123")


@pytest.mark.asyncio
async def test_redeclaring_anchor_replaces_it_and_its_aliases() -> None:
    old = await _anchor("Casa", "mi casa vieja", point=_PT)
    new = await _anchor("casa", "mi casa nueva", point=_CAMPUS)  # mismo nombre, otra grafía
    with connection() as conn:
        assert get_place(conn, 1, old) is None
        assert list_aliases(conn, 1, new) == ["mi casa nueva"]
        n = conn.execute(text("SELECT count(*) FROM geo_place_aliases")).scalar_one()
    assert n == 1  # los alias del ancla vieja se fueron con ella


# ----- alias -------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_match_alias_whole_words_accent_insensitive_longest_wins() -> None:
    uni = await _anchor("Universidad", "Edificio de Ingenieria")
    aula = await _anchor("Aula Magna", "Edificio de Ingeniería Auditorio", point=_PT)
    with connection() as conn:
        # acento y mayúsculas distintos → empareja; el alias más largo gana
        hit = match_alias(conn, 1, "Salón 101, Edificio de INGENIERÍA, Auditorio")
        assert hit is not None and hit.id == aula
        hit = match_alias(conn, 1, "Edificio de Ingeniería, Salón 201")
        assert hit is not None and hit.id == uni
        # «edificio» solo no alcanza; una palabra parcial tampoco («ingenierias»)
        assert match_alias(conn, 1, "Edificio Central") is None
        assert match_alias(conn, 1, "Edificio de Ingenierias") is None
        assert match_alias(conn, 1, "") is None


@pytest.mark.asyncio
async def test_aliases_are_per_user(seed_user2: int) -> None:
    await _anchor("Universidad", "Edificio Norte")
    with connection() as conn:
        assert match_alias(conn, seed_user2, "Edificio Norte") is None


@pytest.mark.asyncio
async def test_add_aliases_rejects_short_and_dedupes() -> None:
    pid = await _anchor("Universidad")
    with connection() as conn:
        with pytest.raises(ValueError):
            add_aliases(conn, 1, pid, ["sede"[:3]])
        assert add_aliases(conn, 1, pid, ["Bloque A", "bloque a", "Bloque B"]) == 2
        assert list_aliases(conn, 1, pid) == ["Bloque A", "Bloque B"]


@pytest.mark.asyncio
async def test_redeclared_alias_repoints_to_latest_place() -> None:
    uni = await _anchor("Universidad", "Auditorio Principal")
    teatro = await _anchor("Teatro", point=_PT)
    with connection() as conn:
        add_aliases(conn, 1, teatro, ["auditorio principal"])  # la última palabra gana
        hit = match_alias(conn, 1, "Auditorio Principal, 3er piso")
        assert hit is not None and hit.id == teatro
        assert list_aliases(conn, 1, uni) == []


@pytest.mark.asyncio
async def test_find_places_by_name_folds() -> None:
    await _anchor("Clínica Dental")
    with connection() as conn:
        assert [p.name for p in find_places_by_name(conn, 1, "clinica dental")] == [
            "Clínica Dental"
        ]
        assert find_places_by_name(conn, 1, "clinica") == []
