"""¿El mensaje es PARA la persona? Correos en Para/CC/CCO, envíos masivos y chats."""

from __future__ import annotations

from typing import Any

from memex.respuestas.dirigido import (
    Persona,
    es_masivo,
    nombres_de_pila,
    via_chat,
    via_correo,
)

YO = Persona(
    correos=frozenset({"yo@gmail.com", "yo@universidad.edu.co"}),
    nombres=frozenset({"Mateo"}),
    usuarios=frozenset({"mateor"}),
    mensajes_propios={"g1": frozenset({"m-propio"})},
    remitentes_en_serie=frozenset({"comunicaciones@universidad.edu.co"}),
)


def _correo(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "from": {"email": "agente@agencia.com", "name": "Agente"},
        "to": [{"email": "yo@gmail.com"}],
        "cc": [],
        "subject": "Verificación de nombres",
    }
    base.update(kw)
    return base


def test_en_para_es_directo_y_en_cc_es_copia() -> None:
    assert via_correo(_correo(), YO) == "directo"
    en_copia = _correo(to=[{"email": "otro@x.com"}], cc=[{"email": "yo@gmail.com"}])
    assert via_correo(en_copia, YO) == "copia"


def test_en_cco_de_alguien_nuevo_es_oculta_y_de_un_envio_en_serie_es_grupo() -> None:
    # El hostel manda la ficha de registro con el huésped en CCO: es para la persona.
    hostel = _correo(**{"from": {"email": "lisbon@hostel.com"}, "to": [], "cc": []})
    assert via_correo(hostel, YO) == "oculta"
    # La dirección de carrera escribe en serie: circular, que igual puede pedirle algo a cada uno.
    lista = _correo(**{"from": {"email": "comunicaciones@universidad.edu.co"}, "to": []})
    assert via_correo(lista, YO) == "grupo"


def test_a_mucha_gente_es_grupo_y_a_otro_no_es_para_la_persona() -> None:
    muchos = [{"email": f"p{i}@x.com"} for i in range(12)] + [{"email": "yo@gmail.com"}]
    assert via_correo(_correo(to=muchos), YO) == "grupo"
    assert via_correo(_correo(to=[{"email": "otro@x.com"}]), YO) is None


def test_lo_propio_no_se_responde() -> None:
    assert via_correo(_correo(is_self=True), YO) is None
    assert via_correo(_correo(**{"from": {"email": "Yo@Universidad.edu.co"}}), YO) is None


def test_masivos_y_automaticos() -> None:
    assert es_masivo(_correo(list_unsubscribe="<mailto:x>"))
    assert es_masivo(_correo(**{"from": {"email": "no-reply@banco.com"}}))
    assert es_masivo(_correo(**{"from": {"email": "receipts+acct@stripe.com"}}))
    assert es_masivo(_correo(auto_submitted="auto-generated"))
    # Una respuesta de una persona desde el buzón de soporte sí conversa.
    assert not es_masivo(
        _correo(**{"from": {"email": "support@agencia.com"}}, subject="Re: mi reserva")
    )
    assert not es_masivo(_correo())


def _chat(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "sender": {"display_name": "Juanita", "is_self": False},
        "chat_id": "g1",
        "chat_kind": "group",
        "text": "alguien tiene el link?",
        "message_id": "m2",
        "reply_to_message_id": None,
    }
    base.update(kw)
    return base


def test_chat_privado_respuesta_y_mencion() -> None:
    assert via_chat(_chat(chat_kind="user"), YO) == "privado"
    assert via_chat(_chat(reply_to_message_id="m-propio"), YO) == "respuesta"
    assert via_chat(_chat(text="Mateo, ¿mandaste el informe?"), YO) == "mencion"
    assert via_chat(_chat(text="cc @mateor"), YO) == "mencion"


def test_en_un_grupo_la_charla_entre_otros_no() -> None:
    assert via_chat(_chat(), YO) is None
    assert via_chat(_chat(reply_to_message_id="m-de-otro"), YO) is None
    assert via_chat(_chat(text="Mateovich"), YO) is None  # palabra completa
    assert via_chat(_chat(sender={"is_self": True}, chat_kind="user"), YO) is None
    assert via_chat(_chat(sender={"is_bot": True}, chat_kind="user"), YO) is None


def test_nombres_de_pila() -> None:
    assert nombres_de_pila(["Mateo Rivera", "Mateo", "Ana"]) == frozenset({"Mateo"})
