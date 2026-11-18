"""Investigación: completar los datos de un asunto con la web oficial (codex falso, sin red).

Se verifica el contrato —qué se le exige al modelo y qué se hace con lo que devuelve—: por defecto
solo propone; al aplicar guarda lo confiable con fuente, no duplica, no guarda credenciales; y el
prompt cierra la búsqueda a fuentes oficiales y prohíbe datos de personas.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from memex.db import connection
from memex.modules.asuntos import datos as asuntos_datos
from memex.modules.asuntos import investigar
from tests.asuntos._seed import asunto

_RESPUESTA = {
    "entidad": "Instituto de Idiomas Ejemplo",
    "sitio_oficial": "https://idiomas.ejemplo.edu.co",
    "hechos": [
        {
            "etiqueta": "Dirección sede Centro",
            "valor": "Carrera 1 # 2-3, Bogotá",
            "fuente": "https://idiomas.ejemplo.edu.co/sedes",
            "cita": "Sede Centro: Carrera 1 # 2-3",
            "confianza": 0.95,
        },
        {
            "etiqueta": "Correo de atención",
            "valor": "info@idiomas.ejemplo.edu.co",
            "fuente": "https://idiomas.ejemplo.edu.co/contacto",
            "cita": "Escríbenos a info@idiomas.ejemplo.edu.co",
            "confianza": 0.9,
        },
        {
            "etiqueta": "Teléfono",
            "valor": "601 000 0000",
            "fuente": "https://directorio.ejemplo/instituto",
            "cita": "Teléfono según un directorio",
            "confianza": 0.4,
        },
        {
            "etiqueta": "Horario",
            "valor": "L-V 7:00-19:00",
            "fuente": "",
            "cita": "",
            "confianza": 0.9,
        },
        {
            "etiqueta": "Contraseña del portal",
            "valor": "1234",
            "fuente": "https://idiomas.ejemplo.edu.co/portal",
            "cita": "",
            "confianza": 0.9,
        },
    ],
    "sin_confirmar": ["Horario de la sede Centro en diciembre"],
}


def _ask(payload: dict[str, Any], prompts: list[str] | None = None) -> Any:
    async def ask(prompt: str) -> str:
        if prompts is not None:
            prompts.append(prompt)
        return json.dumps(payload, ensure_ascii=False)

    return ask


def test_por_defecto_solo_propone(conn: Any) -> None:
    aid = asunto("Curso de inglés del Instituto Ejemplo")
    res = asyncio.run(investigar.investigar_asunto(1, aid, ask=_ask(_RESPUESTA)))
    assert res.dry_run and len(res.investigacion.hechos) == 5 and not res.guardados
    with connection() as c:
        assert asuntos_datos.datos_of(c, 1, aid) == []


def test_aplicar_guarda_lo_confiable_con_fuente_y_no_duplica(conn: Any) -> None:
    aid = asunto("Curso de inglés del Instituto Ejemplo 2")
    res = asyncio.run(
        investigar.investigar_asunto(1, aid, aplicar_cambios=True, ask=_ask(_RESPUESTA))
    )
    assert [h.etiqueta for h in res.guardados] == ["Dirección sede Centro", "Correo de atención"]
    motivos = {h.etiqueta: por for h, por in res.descartados}
    assert "confianza" in motivos["Teléfono"]
    assert motivos["Horario"] == "sin URL de fuente"
    assert motivos["Contraseña del portal"] == "parece una credencial"
    with connection() as c:
        datos = asuntos_datos.datos_of(c, 1, aid)
    assert {d["value"] for d in datos} == {"Carrera 1 # 2-3, Bogotá", "info@idiomas.ejemplo.edu.co"}
    assert all(d["origin"] == "investigacion" and "https://" in d["evidence"] for d in datos)
    otra = asyncio.run(
        investigar.investigar_asunto(1, aid, aplicar_cambios=True, ask=_ask(_RESPUESTA))
    )
    assert not otra.guardados and len(otra.repetidos) == 2


def test_el_prompt_cierra_a_fuentes_oficiales_y_sin_personas(conn: Any) -> None:
    aid = asunto("Curso de inglés del Instituto Ejemplo 3")
    with connection() as c:
        asuntos_datos.add_dato(c, 1, aid, label="Salón", value="314", origin="manual")
    prompts: list[str] = []
    asyncio.run(
        investigar.investigar_asunto(
            1, aid, pedido="el correo de coordinación", ask=_ask(_RESPUESTA, prompts)
        )
    )
    p = prompts[0]
    assert "SOLO fuentes OFICIALES" in p and "NADA sobre personas" in p
    assert "Salón: 314" in p  # lo que ya tiene, para no repetirlo
    assert "el correo de coordinación" in p


def test_parse_tolera_basura() -> None:
    assert investigar.parse_investigacion("no es json").hechos == ()
    inv = investigar.parse_investigacion(
        json.dumps({"hechos": [{"etiqueta": "", "valor": "x"}, "raro"]})
    )
    assert inv.hechos == ()
