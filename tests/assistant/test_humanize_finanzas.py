"""El asistente describe en palabras los verbos de finanzas que escriben: resolver un cobro que no
se movió y administrar suscripciones."""

from __future__ import annotations

from memex.assistant.brain import WRITE_VERBS
from memex.assistant.humanize import describe


def test_resolver_un_cobro_se_describe() -> None:
    assert "resolve" in WRITE_VERBS
    assert describe("memex finance resolve --id 12 --paid") == "Marcar el cobro #12 como ya pagado"
    assert (
        describe("memex finance resolve --id 12 --dismiss")
        == "Marcar que el cobro #12 no aplica (no cuenta como gasto)"
    )
    assert (
        describe("memex finance resolve --id 12 --undo") == "Volver a dejar pendiente el cobro #12"
    )


def test_administrar_suscripciones_se_describe() -> None:
    assert {"subs-add", "subs-edit", "subs-set"} <= set(WRITE_VERBS)
    assert (
        describe(
            "memex finance subs-add --name 'Gimnasio' --amount 120000 --currency COP "
            "--renews-on 2026-10-15"
        )
        == "Agregar suscripción: «Gimnasio», 120.000 COP, renueva el 2026-10-15"
    )
    assert (
        describe("memex finance subs-edit --id 3 --amount 135000")
        == "Corregir la suscripción #3: amount 135000"
    )
