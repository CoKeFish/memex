"""Pistas de nombres mal escritos: comparación por letras, sin LLM."""

from __future__ import annotations

from memex.assistant.pistas import nombres_en, pistas, texto_pistas

NOMBRES = [
    "Proyecto Nébula",
    "Postulación a SEF",
    "Estadía Pensión Alondra",
    "Datos x Redes: Cocktail Hour",
    "Taller 101: Robots que pagan",
    "Campus Startups Hackathon",
]


def test_encuentra_el_nombre_parecido() -> None:
    dicho = "la postulación a SDF ponla en nevula, borra la pensión alondro y el codetail hour"
    assert pistas(dicho, NOMBRES) == [
        ("sdf", "Postulación a SEF"),
        ("nevula", "Proyecto Nébula"),
        ("alondro", "Estadía Pensión Alondra"),
        ("codetail", "Datos x Redes: Cocktail Hour"),
    ]


def test_no_avisa_de_lo_bien_escrito_ni_de_palabras_corrientes() -> None:
    # Bien escrito (con o sin tilde), plural/singular, y verbos que se parecen a una palabra
    # corriente de un título («pagar» ≈ «pagan») no son pistas.
    dicho = "cierra el proyecto nebula, voy a pagar el startup y la postulacion a sef"
    assert pistas(dicho, NOMBRES) == []


def test_tres_letras_solo_contra_siglas() -> None:
    assert pistas("me voy con mis tíos", ["Viaje con Mía", "Postulación a SEF"]) == []
    assert pistas("lo del sdf", ["Postulación a SEF"]) == [("sdf", "Postulación a SEF")]


def test_bloque_para_el_cerebro_y_nombres_de_la_pantalla() -> None:
    pantalla = (
        "la lista de asuntos:\n- «Proyecto Nébula» (asunto 3)\n- «Postulación a SEF» (asunto 9)"
    )
    assert nombres_en(pantalla) == ["Proyecto Nébula", "Postulación a SEF"]
    bloque = texto_pistas("ponlo en nevula", nombres_en(pantalla))
    assert "«nevula» se parece a «Proyecto Nébula»" in bloque
    assert texto_pistas("hola, ¿qué tengo hoy?", nombres_en(pantalla)) == ""
