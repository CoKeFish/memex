"""La ficha del dueño («soy yo») y los datos con nombre: una sola ficha lleva la marca, el
asistente la lee con `memex identidad yo` y cualquier agente con `GET /identidades/yo`; fundir dos
fichas no pierde ni la marca ni los datos."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text

from memex.assistant.brain import looks_like_write
from memex.db import connection
from memex.modules.identidades import yo
from memex.modules.identidades.cli import main as cli
from memex.modules.identidades.merge import merge_identities


def _persona(nombre: str, kind: str = "persona") -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO mod_identidades (user_id, kind, display_name, source) "
                    "VALUES (1, :k, :n, 'manual') RETURNING id"
                ),
                {"k": kind, "n": nombre},
            ).scalar_one()
        )


def _identificador(identity_id: int, kind: str, value: str, platform: str | None = None) -> None:
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO mod_identidades_identifiers "
                "(user_id, identity_id, platform, kind, value, value_norm, source) "
                "VALUES (1, :i, :p, :k, :v, :v, 'manual')"
            ),
            {"i": identity_id, "p": platform or kind, "k": kind, "v": value},
        )


def test_una_sola_ficha_es_la_del_dueno() -> None:
    ana, luis = _persona("Ana Demo"), _persona("Luis Demo")
    empresa = _persona("Talleres Demo", kind="organizacion")
    with connection() as c:
        assert yo.owner_identity_id(c, 1) is None and yo.ficha_del_dueno(c, 1) is None
        yo.set_owner(c, 1, ana)
        assert yo.owner_identity_id(c, 1) == ana
        yo.set_owner(c, 1, luis)  # se la quita a la anterior
        assert yo.owner_identity_id(c, 1) == luis
        with pytest.raises(yo.YoError):
            yo.set_owner(c, 1, empresa)  # el dueño es una persona
        with pytest.raises(yo.YoError):
            yo.set_owner(c, 1, 999_999)
        assert yo.owner_identity_id(c, 1) == luis


def test_la_ficha_junta_lo_que_sirve_para_contestar() -> None:
    ana = _persona("Ana Demo")
    _identificador(ana, "phone", "+57 300 000 0000")
    _identificador(ana, "email", "ana@ejemplo.org")
    _identificador(ana, "handle", "ana_demo", platform="telegram")
    _identificador(ana, "platform_id", "123456", platform="telegram")
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO mod_identidades_sites (user_id, identity_id, label, address) "
                "VALUES (1, :i, 'Casa', 'Calle 1 # 2-3')"
            ),
            {"i": ana},
        )
        yo.set_owner(c, 1, ana)
        yo.set_dato(c, 1, ana, "Cédula", "1.000.000")
        yo.set_dato(c, 1, ana, "  cedula ", "1.000.001")  # misma etiqueta: cambia el valor
        yo.set_dato(c, 1, ana, "Tipo de sangre", "O+")
        f = yo.ficha_del_dueno(c, 1)
        assert f is not None
        assert (f["nombre"], f["es_el_dueno"]) == ("Ana Demo", True)
        assert f["telefonos"] == ["+57 300 000 0000"]
        assert f["correos"] == ["ana@ejemplo.org"]
        # El id interno de la plataforma no le sirve a nadie: solo el usuario.
        assert f["usuarios"] == [{"plataforma": "telegram", "usuario": "ana_demo"}]
        assert f["direcciones"] == [{"nombre": "Casa", "direccion": "Calle 1 # 2-3", "pais": None}]
        assert f["datos"] == [
            {"etiqueta": "cedula", "valor": "1.000.001"},
            {"etiqueta": "Tipo de sangre", "valor": "O+"},
        ]
        assert yo.remove_dato(c, 1, ana, "TIPO DE SANGRE") is True
        assert yo.remove_dato(c, 1, ana, "Tipo de sangre") is False
        with pytest.raises(yo.YoError):
            yo.set_dato(c, 1, ana, " ", "x")


def test_fundir_dos_fichas_conserva_la_marca_y_los_datos() -> None:
    """El dueño aparecía repartido en varias fichas. Al unirlas, la que queda es la suya y trae
    los datos de las dos; si las dos tenían la misma etiqueta vale el de la que queda."""
    queda, sobra = _persona("Ana Demo"), _persona("Ana")
    with connection() as c:
        yo.set_owner(c, 1, sobra)
        yo.set_dato(c, 1, sobra, "Cédula", "de la que sobra")
        yo.set_dato(c, 1, sobra, "Certificado", "AB123")
        yo.set_dato(c, 1, queda, "Cédula", "de la que queda")
        assert merge_identities(c, 1, queda, sobra) is True
        assert yo.owner_identity_id(c, 1) == queda
        assert {d["etiqueta"]: d["valor"] for d in yo.datos(c, queda)} == {
            "Cédula": "de la que queda",
            "Certificado": "AB123",
        }


def test_los_comandos_del_asistente(capsys: pytest.CaptureFixture[str]) -> None:
    ana = _persona("Ana Demo")
    _identificador(ana, "phone", "+57 300 000 0000")
    assert cli(["yo"]) == 1  # todavía no hay ficha marcada
    assert cli(["set-yo", "--id", str(ana)]) == 0
    assert cli(["set-dato", "--yo", "--label", "Cédula", "--value", "1.000.000"]) == 0
    capsys.readouterr()
    assert cli(["yo"]) == 0
    salida = capsys.readouterr().out
    assert "Ana Demo (la ficha del dueño)" in salida
    assert "teléfono: +57 300 000 0000" in salida and "Cédula: 1.000.000" in salida
    assert cli(["set-dato", "--yo", "--label", "cedula", "--remove"]) == 0
    with connection() as c:
        assert yo.datos(c, ana) == []
    # Leer la ficha no pide confirmación; marcarla o guardar un dato sí.
    assert not looks_like_write("memex identidad yo --json")
    assert looks_like_write("memex identidad set-yo --id 3")
    assert looks_like_write("memex identidad set-dato --yo --label Cédula --value 1")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Any:
    from fastapi.testclient import TestClient

    from memex.api.app import app
    from memex.config import settings

    monkeypatch.setattr(settings, "auth_enforced", False)
    monkeypatch.setattr(settings, "api_token", "")
    return TestClient(app)


def test_la_api_para_otros_agentes(client: Any) -> None:
    ana = _persona("Ana Demo")
    _identificador(ana, "phone", "+57 300 000 0000")
    assert client.get("/identidades/yo").status_code == 404
    assert client.get("/owner-profile").json()["ficha"] is None

    r = client.put("/identidades/yo", json={"identity_id": ana})
    assert r.status_code == 200 and r.json()["es_el_dueno"] is True
    assert client.put("/identidades/yo", json={"identity_id": 999_999}).status_code == 422

    r = client.post(f"/identidades/{ana}/datos", json={"label": "Cédula", "value": "1.000.000"})
    assert r.status_code == 200 and r.json() == {"etiqueta": "Cédula", "valor": "1.000.000"}

    ficha = client.get("/identidades/yo").json()
    assert ficha["telefonos"] == ["+57 300 000 0000"]
    assert ficha["datos"] == [{"etiqueta": "Cédula", "valor": "1.000.000"}]
    # Lo mismo llega por el perfil del dueño, que es lo que ya consultan otros agentes.
    assert client.get("/owner-profile").json()["ficha"] == ficha
    detalle = client.get(f"/identidades/{ana}").json()
    assert detalle["is_owner"] is True and detalle["datos"] == ficha["datos"]

    assert client.delete(f"/identidades/{ana}/datos", params={"label": "cedula"}).status_code == 200
    assert client.delete(f"/identidades/{ana}/datos", params={"label": "cedula"}).status_code == 404
    assert client.get("/identidades/yo").json()["datos"] == []


def test_el_bloque_que_reciben_los_modelos_no_lleva_los_datos() -> None:
    """Los datos de la ficha solo se leen cuando alguien los pide: no viajan en cada extracción."""
    from memex.core.owner import get_profile, owner_block, set_profile

    ana = _persona("Ana Demo")
    _identificador(ana, "phone", "+57 300 000 0000")
    with connection() as c:
        yo.set_owner(c, 1, ana)
        yo.set_dato(c, 1, ana, "Cédula", "1.000.000")
        set_profile(c, 1, names=["Ana"])
        bloque = owner_block(get_profile(c, 1))
    assert "Ana" in bloque
    assert "300 000" not in bloque and "1.000.000" not in bloque
