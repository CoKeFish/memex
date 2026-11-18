"""Los enlaces que sirven de un texto: se clasifican por a dónde llevan, se descarta lo que no
sirve para actuar y, en un boletín que anuncia varias cosas, solo valen los de la mención."""

from __future__ import annotations

from memex.documentos.enlaces import MAX_DIRECTOS, enlaces, enlaces_de, ordenar


def _tipos(texto: str) -> list[tuple[str, str]]:
    return [(e.tipo, e.etiqueta) for e in enlaces(texto)]


def test_un_aviso_de_chat_con_su_enlace_y_lo_que_decia_antes() -> None:
    texto = (
        "Llamada de la comunidad\n"
        "🕒 3:30 PM | 4:30 PM\n"
        "🔗 Enlace para unirse: https://meet.google.com/abc-defg-hij\n"
    )
    (e,) = enlaces(texto)
    assert (e.tipo, e.etiqueta, e.host) == ("reunion", "Enlace para unirse", "meet.google.com")
    assert e.url == "https://meet.google.com/abc-defg-hij"


def test_la_sala_escrita_sin_https_en_el_lugar_del_evento() -> None:
    (e,) = enlaces("meet.google.com/abc-defg-hij")
    assert (e.tipo, e.url) == ("reunion", "https://meet.google.com/abc-defg-hij")
    # Un dominio cualquiera sin esquema no es un enlace (un correo, un nombre de archivo).
    assert enlaces("escribe a persona@ejemplo.org o mira informe.final.pdf") == []


def test_cada_sitio_dice_para_que_sirve() -> None:
    texto = (
        "Event Page: https://luma.com/evento-demo?pk=g-AAA\n"
        "My Ticket: https://luma.com/e/ticket/evt-123?pk=g-AAA\n"
        "- Click to join: https://luma.com/join/g-AAA\n"
        "Inscríbete en https://forms.gle/AbCdEf123\n"
        "Únete al grupo: https://chat.whatsapp.com/XyZ987\n"
        "En vivo: https://www.youtube.com/live/abc123\n"
        "Los cupos son limitados. Inscríbete AQUÍ <https://www.ejemplo.edu/eventos/alta?id=7>\n"
        "Bases del concurso: https://www.ejemplo.org/bases.html\n"
        "Web: https://www.ejemplo.org/\n"
    )
    assert _tipos(texto) == [
        ("pagina", "Event Page"),
        ("entrada", "My Ticket"),
        ("reunion", "Click to join"),
        ("inscripcion", "Inscríbete en"),
        ("grupo", "Únete al grupo"),
        ("transmision", "En vivo"),
        ("inscripcion", "Inscríbete AQUÍ"),
        ("otro", "Bases del concurso"),
        ("sitio", "Web"),
    ]
    assert [e.tipo for e in ordenar(enlaces(texto))][:3] == ["reunion", "transmision", "entrada"]


def test_lo_que_no_sirve_para_actuar_se_descarta() -> None:
    texto = (
        "Read online <https://boletin.ejemplo.org/p/numero-12>\n"
        "<https://media.beehiiv.com/cdn-cgi/image/foto.gif>\n"
        "https://cdn.ejemplo.org/banner.png\n"
        "Añadir al calendario: https://calendar.google.com/calendar/render?action=TEMPLATE&text=X\n"
        "https://luma.com/ios?utm_source=email\n"
        "Unsubscribe: https://boletin.ejemplo.org/baja?u=1\n"
        "Logo <https://www.ejemplo.org/inicio>\n"
        "Inscripción: https://luma.com/evento-demo\n"
    )
    assert _tipos(texto) == [("pagina", "Inscripción")]


def test_un_enlace_de_rastreo_sin_nombre_no_se_ofrece() -> None:
    rastreo = "https://clic.ejemplo-envios.com/mk/cl/f/" + "A1b2C3d4" * 12
    texto = f"{rastreo}\n\nEntrar a la plataforma [{rastreo}x]\n\nhttps://ejemplo.org/bases\n"
    assert _tipos(texto) == [("otro", "Entrar a la plataforma"), ("otro", "")]


def test_el_mismo_enlace_escrito_dos_veces_sale_una_y_con_etiqueta() -> None:
    texto = (
        "https://luma.com/evento-demo?pk=g-AAA\n\n"
        "Inscríbete aquí: https://luma.com/evento-demo <https://luma.com/evento-demo>\n"
        "Si aún no te conectas, únete aquí: https://meet.google.com/meet/abc-defg-hij?authuser=0\n"
        "Enlace: https://meet.google.com/abc-defg-hij\n"
    )
    assert _tipos(texto) == [
        ("pagina", "Inscríbete aquí"),
        ("reunion", "Si aún no te conectas, únete aquí"),
    ]


def test_la_misma_sala_de_zoom_con_y_sin_contrasena_es_una_y_gana_la_completa() -> None:
    texto = (
        "Sala: https://us06web.zoom.us/j/1234567890\n"
        "▶ UNIRME POR ZOOM: https://us06web.zoom.us/j/1234567890?pwd=AbCdEf123.1\n"
    )
    (e,) = enlaces(texto)
    assert e.tipo == "reunion"
    assert e.url == "https://us06web.zoom.us/j/1234567890?pwd=AbCdEf123.1"


def test_el_enlace_a_la_vista_y_su_redireccion_son_uno_solo() -> None:
    # Así escribe un boletín la sala: el enlace visible y, entre «< >», la redirección de rastreo.
    rastreo = "https://clic.ejemplo-envios.com/v2/c/" + "a1b2c3d4" * 14
    texto = f"Horarios:\n🇨🇴 3:30 PM\n🇦🇷 5:30 PM\n\n📍meet.google.com/abc-defg-hij <{rastreo}>\n"
    (e,) = enlaces(texto)
    assert (e.tipo, e.url) == ("reunion", "https://meet.google.com/abc-defg-hij")
    # El renglón de arriba es una hora, no un nombre para el enlace.
    assert e.etiqueta == ""
    # Un enlace con nombre conserva el suyo aunque venga envuelto.
    (e,) = enlaces(f"Aplica aquí <{rastreo}>")
    assert (e.tipo, e.etiqueta) == ("inscripcion", "Aplica aquí")


def test_el_enlace_reescrito_por_el_correo_lleva_a_su_destino() -> None:
    texto = (
        "Regístrate <https://nam10.safelinks.protection.outlook.com/"
        "?url=https%3A%2F%2Fluma.com%2Fevento-demo&data=05%7C02>"
    )
    (e,) = enlaces(texto)
    assert (e.url, e.tipo) == ("https://luma.com/evento-demo", "pagina")


def test_las_redes_del_pie_solo_cuentan_si_no_hay_nada_mas() -> None:
    pie = "Síguenos: https://www.instagram.com/ejemplo https://x.com/ejemplo"
    assert [e.tipo for e in enlaces(pie)] == ["red", "red"]
    assert _tipos(f"Inscripción: https://forms.gle/AbCdEf123\n{pie}") == [
        ("inscripcion", "Inscripción")
    ]
    # El canal de quien transmite es el enlace del aviso, no un pie.
    (e,) = enlaces("Kick y X en mis redes.\nYouTube: https://youtube.com/@canal-demo")
    assert (e.tipo, e.etiqueta) == ("red", "YouTube")


def _boletin() -> str:
    partes = ["Boletín de la semana\n"]
    for i in range(MAX_DIRECTOS + 2):
        partes.append(
            f"Taller número {i} de cerámica\nUna tarde para aprender.\n"
            f"Más información <https://ejemplo.org/talleres/{i}>\n" + "relleno " * 120 + "\n"
        )
    partes.append(
        "Encuentro de Lectores de Montaña\nSábado, entrada libre.\n"
        "Reserva tu lugar: https://luma.com/lectores-demo\n" + "relleno " * 120 + "\n"
    )
    partes.append("Cierre: https://ejemplo.org/archivo/semana\n")
    return "".join(partes)


def test_en_un_boletin_solo_valen_los_enlaces_de_la_mencion() -> None:
    texto = _boletin()
    assert len(enlaces(texto)) > MAX_DIRECTOS
    (e,) = enlaces_de(texto, "Encuentro de Lectores de Montaña")
    assert (e.tipo, e.url) == ("pagina", "https://luma.com/lectores-demo")
    # El título que puso memex no es literal: basta con que el renglón junte sus palabras.
    (e,) = enlaces_de(texto, "Encuentro de lectores (montaña)")
    assert e.url == "https://luma.com/lectores-demo"
    # Si el boletín no lo menciona, ninguno: mejor nada que el enlace de otro evento.
    assert enlaces_de(texto, "Feria de Astronomía") == []
    assert enlaces_de(texto) == []


def test_con_pocos_enlaces_el_mensaje_entero_habla_de_eso() -> None:
    texto = "Charla abierta.\nInscripción: https://forms.gle/AbCdEf123\nSala: https://zoom.us/j/123"
    assert [e.tipo for e in enlaces_de(texto, "Otro nombre que no aparece")] == [
        "inscripcion",
        "reunion",
    ]
