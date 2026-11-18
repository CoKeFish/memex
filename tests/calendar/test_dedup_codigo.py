"""Dedup FASE 1 por CÓDIGO con el día corrido. Caso real (2026-10-22): el pase de abordar del
tramo Madrid-Lisboa no trae fecha impresa; la extracción le puso el día del primer tramo y «Vuelo
ZZ 4821 a Lisboa» (23, 06:50) convivió con «Vuelo Madrid-Lisboa (Aerolinea Sur 4821)» (24, 06:30),
sin par (no se solapan) y copiado a Google. El número de vuelo compartido en días seguidos basta
para mandarlos al juez."""

from __future__ import annotations

from datetime import date, time

from memex.modules.calendar.dedup import DedupRow, code_tokens, mark_duplicates
from memex.semantic.embedder import use_embedder

#: El guion largo de los títulos reales («Madrid, guion, Lisboa»): separa palabras, no forma código.
_EN_DASH = chr(0x2013)


def _row(
    event_id: int,
    title: str,
    *,
    starts_on: date,
    start_time: time | None = None,
    ends_on: date | None = None,
    end_time: time | None = None,
    commitment: str = "confirmado",
) -> DedupRow:
    return DedupRow(
        event_id=event_id,
        title=title,
        location="",
        starts_on=starts_on,
        ends_on=ends_on,
        start_time=start_time,
        end_time=end_time,
        commitment=commitment,
    )


def _reasons(new: DedupRow, old: DedupRow) -> list[str]:
    with use_embedder(None):
        return [p.reason for p in mark_duplicates([new], [old])]


def test_code_tokens_saca_numeros_de_vuelo_y_deja_los_anios() -> None:
    assert code_tokens("Vuelo ZZ 4821 a Lisboa") == {"4821"}
    assert code_tokens(f"Vuelo Madrid{_EN_DASH}Lisboa (Aerolinea Sur 4821)") == {"4821"}
    assert code_tokens(f"Vuelo AS73 Bogotá{_EN_DASH}Madrid") == {"as73"}
    assert code_tokens("Programa Intensivo - Nivel C1-2") == {"c1-2"}
    # un año suelto, un número de un dígito o de dos letras no identifican nada
    assert code_tokens("Congreso de la Red 2026") == frozenset()
    assert code_tokens("Hackatón Claro: Día 3") == frozenset()
    assert code_tokens("Vuelo AS 73 a Madrid") == frozenset()


def test_mismo_numero_de_vuelo_en_dias_seguidos_va_al_juez() -> None:
    # Tal cual quedaron en la base (hora de Bogotá): el bueno cruza la medianoche del 23 al 24.
    bueno = _row(
        2463,
        f"Vuelo Madrid{_EN_DASH}Lisboa (Aerolinea Sur 4821)",
        starts_on=date(2026, 10, 23),
        start_time=time(23, 30),
        ends_on=date(2026, 10, 24),
        end_time=time(0, 50),
    )
    corrido = _row(
        2534, "Vuelo ZZ 4821 a Lisboa", starts_on=date(2026, 10, 22), start_time=time(23, 50)
    )
    assert _reasons(corrido, bueno) == ["next-day+same-code"]
    # también si el corrido es el posterior, y aunque uno sea todo el día
    tarde = _row(9, "Vuelo ZZ 4821 a Lisboa", starts_on=date(2026, 10, 25))
    assert _reasons(tarde, bueno) == ["next-day+same-code"]


def test_sin_codigo_compartido_o_a_dos_dias_no_es_par() -> None:
    a = _row(1, f"Vuelo Madrid{_EN_DASH}Lisboa (Aerolinea Sur 4821)", starts_on=date(2026, 10, 24))
    # otro código: tramos distintos del mismo viaje, cada uno su día
    assert _reasons(_row(2, "Vuelo UX 1160 a Madrid", starts_on=date(2026, 10, 25)), a) == []
    # a dos días ya no es un día corrido
    assert _reasons(_row(3, "Vuelo ZZ 4821 a Lisboa", starts_on=date(2026, 10, 26)), a) == []
    # el año no cuenta como código
    assert (
        _reasons(
            _row(4, "Congreso de la Red 2026", starts_on=date(2026, 10, 28)),
            _row(5, "Hackatón de la Red 2026", starts_on=date(2026, 10, 27)),
        )
        == []
    )


def test_solo_entre_eventos_propios() -> None:
    """Un anuncio con número («Webinar 101») que se repite un día tras otro no es un duplicado
    de nadie: la regla, como `own-same-slot`, es para lo que la persona tiene en SU agenda."""
    a = _row(1, "Webinar 101 de la comunidad", starts_on=date(2026, 11, 3), commitment="anuncio")
    b = _row(2, "Webinar 101 de la comunidad", starts_on=date(2026, 11, 4), commitment="anuncio")
    assert _reasons(b, a) == []
    assert _reasons(b, _row(3, "Webinar 101", starts_on=date(2026, 11, 3))) == []
