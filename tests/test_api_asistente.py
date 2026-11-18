"""El chat de la app: texto, nota de voz y botones van al MISMO gateway del bot (acá uno falso)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from memex.assistant.gateway import Incoming, Outgoing


class _GatewayFalso:
    def __init__(self) -> None:
        self.recibidos: list[Incoming] = []
        self.audio_existia = False

    async def handle(self, inc: Incoming, send: Any, streamer: Any = None) -> None:
        self.recibidos.append(inc)
        if inc.audio is not None:
            self.audio_existia = Path(inc.audio).exists()
        if inc.kind == "callback":
            await send(Outgoing("Hecho: agendado."))
            return
        await send(
            Outgoing(
                "Propongo agendar.",
                [("✅ Confirmar", "memex:confirm:ab"), ("❌ Cancelar", "memex:cancel:ab")],
            )
        )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Any:
    from fastapi.testclient import TestClient

    from memex.api.app import app
    from memex.api.routers import asistente
    from memex.config import settings

    monkeypatch.setattr(settings, "auth_enforced", False)
    monkeypatch.setattr(settings, "api_token", "")
    falso = _GatewayFalso()

    async def _gw(user_id: int) -> Any:
        return falso

    monkeypatch.setattr(asistente, "_gateway", _gw)
    c = TestClient(app)
    c.falso = falso  # type: ignore[attr-defined]
    return c


def test_texto_devuelve_mensajes_con_botones(client: Any) -> None:
    r = client.post("/asistente/mensaje", data={"texto": "agenda la cita"})
    assert r.status_code == 200, r.text
    [m] = r.json()["mensajes"]
    assert m["texto"] == "Propongo agendar."
    assert [b["accion"] for b in m["botones"]] == ["memex:confirm:ab", "memex:cancel:ab"]
    inc = client.falso.recibidos[-1]
    assert (inc.kind, inc.text) == ("text", "agenda la cita") and inc.chat_id < 0


def test_audio_llega_como_nota_de_voz_y_se_borra(client: Any) -> None:
    r = client.post(
        "/asistente/mensaje",
        files={"audio": ("nota.webm", b"\x1aE\xdf\xa3fake", "audio/webm")},
    )
    assert r.status_code == 200, r.text
    inc = client.falso.recibidos[-1]
    assert inc.kind == "voice" and inc.audio is not None and inc.audio.suffix == ".webm"
    assert client.falso.audio_existia and not Path(inc.audio).exists()


def test_contexto_de_pantalla_llega_al_gateway(client: Any) -> None:
    r = client.post(
        "/asistente/mensaje",
        data={"contexto": "el asunto «Beca» (id 5)"},
        files={"audio": ("nota.webm", b"\x1aE\xdf\xa3fake", "audio/webm")},
    )
    assert r.status_code == 200, r.text
    assert client.falso.recibidos[-1].context == "el asunto «Beca» (id 5)"


def test_boton_y_mensaje_vacio(client: Any) -> None:
    r = client.post("/asistente/accion", json={"accion": "memex:confirm:ab"})
    assert r.json()["mensajes"][0]["texto"] == "Hecho: agendado."
    assert client.falso.recibidos[-1].callback_data == "memex:confirm:ab"
    assert client.post("/asistente/mensaje", data={"texto": "  "}).status_code == 422


def test_voz_en_json_base64(client: Any) -> None:
    """La app manda la nota en JSON (base64)."""
    import base64

    r = client.post(
        "/asistente/voz",
        json={
            "audio_b64": base64.b64encode(b"\x1aE\xdf\xa3fake").decode(),
            "tipo": "audio/webm;codecs=opus",
            "contexto": "la agenda",
        },
    )
    assert r.status_code == 200, r.text
    inc = client.falso.recibidos[-1]
    assert inc.kind == "voice" and inc.audio.suffix == ".webm" and inc.context == "la agenda"
    assert client.falso.audio_existia and not Path(inc.audio).exists()
    assert client.post("/asistente/voz", json={"audio_b64": "no es base64!"}).status_code == 422


def test_escrito_en_json(client: Any) -> None:
    r = client.post("/asistente/escrito", json={"texto": "¿qué tengo mañana?", "contexto": "«Hoy»"})
    assert r.status_code == 200, r.text
    inc = client.falso.recibidos[-1]
    assert (inc.kind, inc.text, inc.context) == ("text", "¿qué tengo mañana?", "«Hoy»")
    assert client.post("/asistente/escrito", json={"texto": "   "}).status_code == 422


def test_fotos_van_juntas_en_un_turno_y_se_borran(client: Any) -> None:
    import base64

    vistos: list[bool] = []
    original = client.falso.handle

    async def handle(inc: Incoming, send: Any, streamer: Any = None) -> None:
        vistos.extend(Path(p).exists() for p in inc.images)
        await original(inc, send, streamer)

    client.falso.handle = handle
    foto = base64.b64encode(b"\xff\xd8\xff fake jpeg").decode()
    r = client.post(
        "/asistente/fotos",
        json={
            "imagenes": [{"b64": foto, "tipo": "image/jpeg"}, {"b64": foto, "tipo": "image/png"}],
            "texto": "crea un asunto con estas",
            "contexto": "el chat",
        },
    )
    assert r.status_code == 200, r.text
    inc = client.falso.recibidos[-1]
    assert (inc.kind, inc.text, inc.channel) == ("photo", "crea un asunto con estas", "app")
    assert [Path(p).suffix for p in inc.images] == [".jpg", ".png"] and inc.views
    assert vistos == [True, True] and not any(Path(p).exists() for p in inc.images)

    assert client.post("/asistente/fotos", json={"imagenes": []}).status_code == 422
    malo = {"imagenes": [{"b64": "no es base64!", "tipo": "image/jpeg"}]}
    assert client.post("/asistente/fotos", json=malo).status_code == 422
    pdf = {"imagenes": [{"b64": foto, "tipo": "application/pdf"}]}
    assert client.post("/asistente/fotos", json=pdf).status_code == 422


def test_conversaciones_guardadas_y_sus_mensajes(client: Any) -> None:
    from memex.assistant import sesiones, turnos

    chat = -1_000_001  # el chat de la app del usuario 1
    vieja = sesiones.crear(1, "app", chat, "Viaje a Lima")
    turnos.guardar(
        user_id=1,
        chat_id=chat,
        canal="app",
        kind="text",
        texto="¿qué vuelos hay?",
        respuesta="Dos.",
        session_id=vieja.id,
    )
    actual = sesiones.crear(1, "app", chat, "Órdenes médicas")
    turnos.guardar(
        user_id=1,
        chat_id=chat,
        canal="app",
        kind="photo",
        texto="[3 fotos] crea un asunto\n\n[En la app, el usuario estaba viendo: el chat]",
        respuesta="Propongo…",
        session_id=actual.id,
        notas="tarea 4: x",
    )
    turnos.guardar(
        user_id=1,
        chat_id=chat,
        canal="app",
        kind="photo",
        texto=(
            "[foto] Foto adjunta sin texto: interpretala (recibo, pantallazo, invitación) y "
            "proponé lo que corresponda."
        ),
        respuesta="Es un recibo.",
        session_id=actual.id,
    )
    de_otro = sesiones.crear(1, "telegram", 55, "No es de la app")
    client.falso.conversacion_actual = lambda chat_id, **kw: actual.id

    lista = client.get("/asistente/conversaciones").json()["conversaciones"]
    assert [(c["titulo"], c["turnos"], c["actual"]) for c in lista] == [
        ("Órdenes médicas", 2, True),
        ("Viaje a Lima", 1, False),
    ]

    mensajes = client.get(f"/asistente/conversaciones/{actual.id}").json()["mensajes"]
    assert [(m["de"], m["texto"], m["fotos"]) for m in mensajes] == [
        ("yo", "crea un asunto", 3),  # sin la marca de fotos ni lo que había en pantalla
        ("memex", "Propongo…", 0),  # sin las notas internas
        ("yo", "", 1),  # una foto sin texto: no dijo nada
        ("memex", "Es un recibo.", 0),
    ]
    assert client.get(f"/asistente/conversaciones/{de_otro.id}").status_code == 404
    assert client.get("/asistente/conversaciones/999999").status_code == 404
