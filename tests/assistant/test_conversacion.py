"""La conversación con el asistente: un mensaje que llega mientras trabaja reemplaza el turno (y
se responde todo junto), dura hasta `/nuevo`, queda guardada entre reinicios, se puede retomar,
deshacer, detener, y cuando crece se resume."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from memex.assistant import comandos, sesiones
from memex.assistant.brain import TurnRequest, TurnResult
from memex.assistant.gateway import Gateway, Incoming, Outgoing
from memex.assistant.session import SessionStore
from memex.db import connection

from .test_gateway import FakeExecutor, FakeStt, _collector

TG = 7289  # un id de Telegram: NO existe en `users`
ALLOWED = frozenset({TG})


class SlowBrain:
    """Cerebro que se queda trabajando hasta que lo sueltan (o lo cancelan)."""

    def __init__(self) -> None:
        self.requests: list[TurnRequest] = []
        self.cancelled = 0
        self.release = asyncio.Event()
        self.started = asyncio.Event()
        self.replies: list[TurnResult] = []

    async def run(self, req: TurnRequest) -> TurnResult:
        self.requests.append(req)
        self.started.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        return self.replies.pop(0) if self.replies else TurnResult(reply=f"ok: {req.text}")


class EchoBrain:
    def __init__(self) -> None:
        self.requests: list[TurnRequest] = []

    async def run(self, req: TurnRequest) -> TurnResult:
        self.requests.append(req)
        return TurnResult(reply=f"r{len(self.requests)}")


def _gw(
    brain: Any,
    *,
    store: SessionStore | None = None,
    summarizer: Any = None,
    series_wait_s: float = 0.08,
    photo_grace_s: float = 0.0,
) -> Gateway:
    return Gateway(
        brain=brain,
        transcriber=FakeStt(),
        executor=FakeExecutor(),  # type: ignore[arg-type]
        sessions=store or SessionStore(),
        allowed_ids=ALLOWED,
        codex_wait_s=1.0,
        codex_wait_max_s=2.5,
        summarizer=summarizer,
        series_wait_s=series_wait_s,
        photo_grace_s=photo_grace_s,
    )


def _tg(kind: str = "text", **kw: Any) -> Incoming:
    return Incoming(55, TG, kind, interruptible=True, **kw)  # type: ignore[arg-type]


def _fotos(tmp_path: Path, n: int) -> list[Path]:
    out = []
    for i in range(n):
        p = tmp_path / f"orden{i}.jpg"
        p.write_bytes(b"jpg")
        out.append(p)
    return out


async def _say(gw: Gateway, text_: str, outs_send: Any) -> None:
    await gw.handle(_tg(text=text_), outs_send)


# ----------------------------------------------------------------- redirigir el turno en curso
@pytest.mark.asyncio
async def test_fotos_y_despues_la_instruccion_se_responden_una_sola_vez(tmp_path: Path) -> None:
    """El caso difícil (2026-11-13): un lote de fotos empieza a leerse y entonces llega la
    instrucción. El turno de las fotos se corta y el cerebro recibe fotos + instrucción juntas."""
    brain = SlowBrain()
    gw = _gw(brain)
    outs, send = _collector()
    fotos = _fotos(tmp_path, 8)

    primero = asyncio.create_task(gw.handle(_tg("photo", images=fotos), send))
    await brain.started.wait()
    assert "8 fotos" in brain.requests[0].text and len(brain.requests[0].images) == 8

    brain.started.clear()
    segundo = asyncio.create_task(gw.handle(_tg(text="Creá un asunto con todas las órdenes"), send))
    await brain.started.wait()
    await primero
    assert brain.cancelled == 1  # el cerebro dejó de leer las fotos solas
    req = brain.requests[1]
    assert req.text == "Creá un asunto con todas las órdenes" and len(req.images) == 8
    assert all(p.exists() for p in fotos)  # los archivos siguen para el turno que reemplaza

    brain.release.set()
    await segundo
    respuestas = [o.text for o in outs]
    assert respuestas[0].startswith("⏩")  # aviso de que se sumó, no una respuesta a medias
    assert respuestas[1:] == ["ok: Creá un asunto con todas las órdenes"]
    assert not any(p.exists() for p in fotos)  # y al terminar se borran
    # En el historial quedó UN intercambio, con las fotos y la instrucción.
    session = gw._sessions.get(55)
    assert [m.texto for m in session.history if m.rol == "usuario"] == [
        "[8 fotos] Creá un asunto con todas las órdenes"
    ]


@pytest.mark.asyncio
async def test_fotos_de_a_una_no_reinician_la_lectura_con_cada_foto(tmp_path: Path) -> None:
    """Así llegó el caso real (2026-11-13): no un álbum, sino una foto cada ~15 s. La primera
    empieza a leerse; desde la segunda se espera a que la racha termine o llegue la instrucción,
    en vez de cortar y reiniciar el cerebro con cada foto (y avisar cada vez)."""
    brain = SlowBrain()
    gw = _gw(brain, series_wait_s=5.0)
    outs, send = _collector()
    fotos = _fotos(tmp_path, 4)

    tareas = [asyncio.create_task(gw.handle(_tg("photo", images=[fotos[0]]), send))]
    await brain.started.wait()
    for f in fotos[1:]:
        tareas.append(asyncio.create_task(gw.handle(_tg("photo", images=[f]), send)))
        await asyncio.sleep(0.03)
    assert len(brain.requests) == 1 and brain.cancelled == 1  # solo se cortó la primera
    assert [o.text for o in outs] == ["⏩ Voy sumando lo que mandes y respondo todo junto."]

    brain.started.clear()
    tareas.append(asyncio.create_task(gw.handle(_tg(text="creá un asunto con todas"), send)))
    await brain.started.wait()  # con la instrucción ya no se espera más
    assert len(brain.requests) == 2 and len(brain.requests[1].images) == 4
    assert brain.requests[1].text == "creá un asunto con todas"
    brain.release.set()
    await asyncio.gather(*tareas)
    assert [o.text for o in outs][1:] == ["ok: creá un asunto con todas"]
    assert not any(p.exists() for p in fotos)


@pytest.mark.asyncio
async def test_una_racha_de_fotos_sin_instruccion_se_lee_junta_al_terminar(tmp_path: Path) -> None:
    brain = SlowBrain()
    gw = _gw(brain, series_wait_s=0.1)
    outs, send = _collector()
    fotos = _fotos(tmp_path, 3)
    tareas = [asyncio.create_task(gw.handle(_tg("photo", images=[fotos[0]]), send))]
    await brain.started.wait()
    brain.started.clear()
    for f in fotos[1:]:
        tareas.append(asyncio.create_task(gw.handle(_tg("photo", images=[f]), send)))
        await asyncio.sleep(0.03)
    assert len(brain.requests) == 1  # sigue esperando: la racha no terminó
    await brain.started.wait()  # pasó el silencio: arranca con las tres
    assert len(brain.requests[1].images) == 3 and "3 fotos" in brain.requests[1].text
    brain.release.set()
    await asyncio.gather(*tareas)
    assert len([o for o in outs if o.text.startswith("⏩")]) == 1


@pytest.mark.asyncio
async def test_parar_suelta_una_racha_que_todavia_espera(tmp_path: Path) -> None:
    brain = SlowBrain()
    gw = _gw(brain, series_wait_s=5.0)
    outs, send = _collector()
    fotos = _fotos(tmp_path, 2)
    t1 = asyncio.create_task(gw.handle(_tg("photo", images=[fotos[0]]), send))
    await brain.started.wait()
    t2 = asyncio.create_task(gw.handle(_tg("photo", images=[fotos[1]]), send))
    await asyncio.sleep(0.05)
    await gw.handle(_tg(text="/parar"), send)
    await asyncio.gather(t1, t2)
    assert len(brain.requests) == 1 and outs[-1].text == "⏹ Detenido."
    assert not any(p.exists() for p in fotos)
    # Y el chat queda sano: el siguiente mensaje se atiende normal.
    brain.release.set()
    await _say(gw, "hola", send)
    assert outs[-1].text == "ok: hola"


@pytest.mark.asyncio
async def test_una_foto_respondida_rapido_espera_por_si_viene_otra(tmp_path: Path) -> None:
    """Con un lector rápido la respuesta a la primera foto está lista antes de que llegue la
    segunda: se la retiene un momento; si llega otra foto, se descarta y se responde todo junto
    (si no, cada foto de la racha tendría su propia respuesta)."""
    brain = EchoBrain()  # responde al instante
    gw = _gw(brain, series_wait_s=0.08, photo_grace_s=0.3)
    outs, send = _collector()
    fotos = _fotos(tmp_path, 3)
    tareas = []
    for f in fotos:
        tareas.append(asyncio.create_task(gw.handle(_tg("photo", images=[f]), send)))
        await asyncio.sleep(0.05)
    await asyncio.gather(*tareas)
    assert [len(r.images) for r in brain.requests] == [1, 3]  # la foto sola y después las tres
    assert [o.text for o in outs] == ["⏩ Voy sumando lo que mandes y respondo todo junto.", "r2"]
    session = gw._sessions.get(55)
    assert [m.texto[:9] for m in session.history if m.rol == "usuario"] == ["[3 fotos]"]

    # Una foto sola: su respuesta sale al pasar el respiro, sin aviso ni repetición.
    sola = _fotos(tmp_path, 1)
    await gw.handle(_tg("photo", images=sola), send)
    assert [o.text for o in outs][2:] == ["r3"] and len(brain.requests) == 3

    # Con texto no hay respiro: ya dijo qué quiere.
    con_texto = _fotos(tmp_path, 1)
    t0 = asyncio.get_running_loop().time()
    await gw.handle(_tg("photo", images=con_texto, text="registrá este recibo"), send)
    assert asyncio.get_running_loop().time() - t0 < 0.2


@pytest.mark.asyncio
async def test_varios_mensajes_mientras_trabaja_se_juntan_en_un_turno() -> None:
    brain = SlowBrain()
    gw = _gw(brain)
    outs, send = _collector()
    t1 = asyncio.create_task(_say(gw, "anotá que pagué el arriendo", send))
    await brain.started.wait()
    brain.started.clear()
    t2 = asyncio.create_task(_say(gw, "fueron 900 mil", send))
    t3 = asyncio.create_task(_say(gw, "ayer", send))
    await brain.started.wait()
    brain.release.set()
    await asyncio.gather(t1, t2, t3)
    assert [r.text for r in brain.requests] == [
        "anotá que pagué el arriendo",
        "anotá que pagué el arriendo\nfueron 900 mil\nayer",
    ]
    assert [o.text for o in outs if not o.text.startswith("⏩")] == [
        "ok: anotá que pagué el arriendo\nfueron 900 mil\nayer"
    ]


@pytest.mark.asyncio
async def test_un_canal_de_pedido_y_respuesta_hace_fila_sin_cortar() -> None:
    """La app espera la respuesta de cada pedido: sus turnos no se reemplazan entre sí."""
    brain = SlowBrain()
    gw = Gateway(
        brain=brain,
        transcriber=FakeStt(),
        executor=FakeExecutor(),  # type: ignore[arg-type]
        sessions=SessionStore(),
        allowed_ids=frozenset({1}),
    )
    outs, send = _collector()
    t1 = asyncio.create_task(gw.handle(Incoming(-9, 1, "text", text="uno", channel="app"), send))
    await brain.started.wait()
    t2 = asyncio.create_task(gw.handle(Incoming(-9, 1, "text", text="dos", channel="app"), send))
    await asyncio.sleep(0.02)
    brain.release.set()
    await asyncio.gather(t1, t2)
    assert brain.cancelled == 0 and [o.text for o in outs] == ["ok: uno", "ok: dos"]


@pytest.mark.asyncio
async def test_si_escrito_mientras_trabaja_confirma_y_no_corta_el_turno() -> None:
    brain = SlowBrain()
    brain.replies = [TurnResult(reply="propongo", proposed_commands=["memex tareas add --title X"])]
    gw = _gw(brain)
    _outs, send = _collector()
    brain.release.set()
    await _say(gw, "creá la tarea X", send)
    brain.release.clear()
    brain.started.clear()
    t1 = asyncio.create_task(_say(gw, "¿y qué tengo mañana?", send))
    await brain.started.wait()
    t2 = asyncio.create_task(_say(gw, "sí", send))
    await asyncio.sleep(0.02)
    assert brain.cancelled == 0
    brain.release.set()
    await asyncio.gather(t1, t2)
    ex: Any = gw._executor
    assert ex.ran == ["memex tareas add --title X"]


@pytest.mark.asyncio
async def test_parar_corta_el_turno_y_no_deja_respuesta(tmp_path: Path) -> None:
    brain = SlowBrain()
    gw = _gw(brain)
    outs, send = _collector()
    fotos = _fotos(tmp_path, 2)
    t1 = asyncio.create_task(gw.handle(_tg("photo", images=fotos), send))
    await brain.started.wait()
    await gw.handle(_tg(text="/parar"), send)
    await t1
    assert brain.cancelled == 1 and [o.text for o in outs] == ["⏹ Detenido."]
    assert not any(p.exists() for p in fotos)
    assert gw._sessions.get(55).history == []
    await gw.handle(_tg(text="/parar"), send)
    assert outs[-1].text == "No hay nada corriendo."


# ----------------------------------------------------------------------------- conversaciones
@pytest.mark.asyncio
async def test_la_conversacion_no_se_corta_sola_y_nuevo_empieza_de_cero() -> None:
    brain = EchoBrain()
    gw = _gw(brain)
    outs, send = _collector()
    for i in range(12):  # antes: tope de 8 turnos, lo viejo se caía en silencio
        await _say(gw, f"m{i}", send)
    assert [t for r, t in brain.requests[-1].history if r == "usuario"] == [
        f"m{i}" for i in range(11)
    ]
    await _say(gw, "/nuevo viaje a Lima", send)
    assert "Conversación nueva «viaje a Lima»" in outs[-1].text
    await _say(gw, "hola", send)
    assert brain.requests[-1].history == []


@pytest.mark.asyncio
async def test_queda_guardada_entre_reinicios_y_se_puede_retomar() -> None:
    brain = EchoBrain()
    gw = _gw(brain, store=SessionStore(persist=True))
    outs, send = _collector()
    await _say(gw, "las órdenes médicas quedaron pendientes", send)
    await _say(gw, "son cinco", send)
    await _say(gw, "/nuevo", send)
    await _say(gw, "cuánto gasté en mercado", send)

    # El turno quedó a nombre del usuario de memex (el id de Telegram no existe en `users`:
    # con él no se guardaba ninguno) y dentro de su conversación.
    with connection() as c:
        rows = c.execute(
            text("SELECT user_id, session_id, texto FROM assistant_turns ORDER BY id")
        ).all()
    assert [r[0] for r in rows] == [1, 1, 1]
    assert rows[0][1] == rows[1][1] != rows[2][1] and rows[2][1] is not None

    # Reinicio del bot: otro gateway, otra memoria. Sigue en la conversación más reciente.
    brain2 = EchoBrain()
    gw2 = _gw(brain2, store=SessionStore(persist=True))
    await _say(gw2, "¿y en transporte?", send)
    assert brain2.requests[0].history == [
        ("usuario", "cuánto gasté en mercado"),
        ("asistente", "r3"),
    ]

    await _say(gw2, "/sesiones", send)
    lista = outs[-1].text
    assert "1. ● cuánto gasté en mercado — 2 intercambio(s)" in lista
    assert "2. las órdenes médicas quedaron pendientes — 2 intercambio(s)" in lista

    await _say(gw2, "/retomar órdenes", send)
    assert outs[-1].text.startswith("Retomé «las órdenes médicas quedaron pendientes»")
    await _say(gw2, "¿cuántas eran?", send)
    assert [t for r, t in brain2.requests[-1].history if r == "usuario"] == [
        "las órdenes médicas quedaron pendientes",
        "son cinco",
    ]
    assert sesiones.actual("telegram", 55).title == "las órdenes médicas quedaron pendientes"  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_titulo_estado_deshacer_y_reintentar() -> None:
    brain = EchoBrain()
    gw = _gw(brain, store=SessionStore(persist=True))
    outs, send = _collector()
    await _say(gw, "/titulo", send)
    assert "todavía no tiene título" in outs[-1].text
    await _say(gw, "qué tengo mañana", send)
    await _say(gw, "/titulo", send)
    assert outs[-1].text == "Esta conversación se llama «qué tengo mañana»."
    await _say(gw, "/titulo Agenda de la semana", send)
    await _say(gw, "y pasado", send)
    await _say(gw, "/estado", send)
    assert "«Agenda de la semana»" in outs[-1].text and "2 intercambio(s)" in outs[-1].text

    await _say(gw, "/deshacer", send)
    assert "«y pasado»" in outs[-1].text
    await _say(gw, "y el viernes", send)
    assert [t for r, t in brain.requests[-1].history if r == "usuario"] == ["qué tengo mañana"]

    await _say(gw, "/reintentar", send)
    assert brain.requests[-1].text == "y el viernes"
    assert [t for r, t in brain.requests[-1].history if r == "usuario"] == ["qué tengo mañana"]

    # Tras un reinicio, lo deshecho sigue fuera del contexto.
    brain2 = EchoBrain()
    gw2 = _gw(brain2, store=SessionStore(persist=True))
    await _say(gw2, "hola", send)
    assert [t for r, t in brain2.requests[0].history if r == "usuario"] == [
        "qué tengo mañana",
        "y el viernes",
    ]

    await _say(gw2, "/noexiste", send)
    assert outs[-1].text == "No conozco /noexiste. /ayuda lista los comandos."
    await _say(gw2, "/ayuda", send)
    assert outs[-1].text == comandos.AYUDA and "/nuevo" in comandos.AYUDA


@pytest.mark.asyncio
async def test_cuando_crece_lo_viejo_se_resume_y_lo_reciente_queda_textual() -> None:
    vistos: list[tuple[str, int]] = []

    async def resumir(previo: str, mensajes: Sequence[tuple[str, str]]) -> str:
        vistos.append((previo, len(mensajes)))
        return f"resumen de {len(mensajes)} mensajes" + (f" + ({previo})" if previo else "")

    brain = EchoBrain()
    store = SessionStore(keep_turns=2, compact_at_turns=4, persist=True)
    gw = _gw(brain, store=store, summarizer=resumir)
    outs, send = _collector()
    for i in range(6):
        await _say(gw, f"m{i}", send)
    # Al pasar de 4 intercambios se resumieron los 3 más viejos y quedaron 2 textuales.
    assert vistos == [("", 6)]
    h = brain.requests[-1].history
    assert h[0] == (
        "asistente",
        "(resumen de lo conversado antes en este chat)\nresumen de 6 mensajes",
    )
    assert [t for r, t in h[1:] if r == "usuario"] == ["m3", "m4"]

    # El resumen también sobrevive al reinicio, sin duplicar lo ya resumido.
    brain2 = EchoBrain()
    gw2 = _gw(brain2, store=SessionStore(keep_turns=2, compact_at_turns=4, persist=True))
    await _say(gw2, "sigo", send)
    h2 = brain2.requests[0].history
    assert h2[0][1].endswith("resumen de 6 mensajes")
    assert [t for r, t in h2[1:] if r == "usuario"] == ["m3", "m4", "m5"]

    await _say(gw, "/compactar", send)
    assert outs[-1].text.startswith("Resumí ")


@pytest.mark.asyncio
async def test_sin_resumidor_lo_viejo_se_descarta_en_vez_de_crecer_sin_fin() -> None:
    brain = EchoBrain()
    gw = _gw(brain, store=SessionStore(keep_turns=2, compact_at_turns=3))
    outs, send = _collector()
    for i in range(5):
        await _say(gw, f"m{i}", send)
    assert [t for r, t in brain.requests[-1].history if r == "usuario"] == ["m2", "m3"]
    await _say(gw, "/compactar", send)
    assert outs[-1].text in (
        "No pude resumir ahora; la conversación queda como estaba.",
        "Todavía no hay nada para compactar.",
    )


@pytest.mark.asyncio
async def test_un_usuario_no_autorizado_no_deja_archivos(tmp_path: Path) -> None:
    gw = _gw(EchoBrain())
    outs: list[Outgoing] = []

    async def send(o: Outgoing) -> None:
        outs.append(o)

    fotos = _fotos(tmp_path, 1)
    await gw.handle(Incoming(55, 999, "photo", images=fotos, interruptible=True), send)
    assert "autorizados" in outs[0].text and not fotos[0].exists()


@pytest.mark.asyncio
async def test_lo_que_el_cerebro_identifico_queda_para_el_turno_siguiente() -> None:
    """Las notas internas (qué tareas y asuntos encontró) no se muestran, pero el próximo turno
    las ve: sin ellas, «poné todas esas en un asunto» dejaba afuera las que no recordaba."""

    class NotasBrain(EchoBrain):
        async def run(self, req: TurnRequest) -> TurnResult:
            self.requests.append(req)
            return TurnResult(reply="Son cinco órdenes.", notes="tarea 467: ecografía (asunto 294)")

    brain = NotasBrain()
    gw = _gw(brain, store=SessionStore(persist=True))
    outs, send = _collector()
    await _say(gw, "mirá estas órdenes", send)
    assert outs[-1].text == "Son cinco órdenes."  # al chat va solo la respuesta
    await _say(gw, "ponelas todas en un asunto", send)
    assert brain.requests[1].history[-1] == (
        "asistente",
        "(notas internas de ese turno; el usuario no las ve)\ntarea 467: ecografía (asunto 294)",
    )
    # Y sobreviven al reinicio, igual que el resto de la conversación.
    brain2 = NotasBrain()
    gw2 = _gw(brain2, store=SessionStore(persist=True))
    await _say(gw2, "¿cuál faltaba?", send)
    assert sum("tarea 467" in t for _, t in brain2.requests[0].history) == 2


@pytest.mark.asyncio
async def test_la_app_retoma_por_identificador() -> None:
    brain = EchoBrain()
    gw = _gw(brain, store=SessionStore(persist=True))
    outs, send = _collector()
    await _say(gw, "primera conversación", send)
    primera = gw.conversacion_actual(55, canal="telegram", user_id=1)
    await _say(gw, "/nuevo", send)
    assert gw.conversacion_actual(55, canal="telegram", user_id=1) is None  # nueva, sin mensajes
    await _say(gw, "segunda conversación", send)
    await _say(gw, f"/retomar id:{primera}", send)
    assert outs[-1].text.startswith("Retomé «primera conversación»")
    assert gw.conversacion_actual(55, canal="telegram", user_id=1) == primera
    await _say(gw, "/retomar id:999999", send)
    assert outs[-1].text.startswith("No encontré una conversación")
