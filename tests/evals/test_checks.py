"""Verificación pura de un caso: lo que salió contra lo esperado."""

from __future__ import annotations

import pytest

from memex.evals.checks import ExpectError, evaluate, label_of, validate_expect

_TAREAS = [
    {"title": "Publicar la lista de tareas", "kind": "tarea", "due_on": None},
    {"title": "Unificar la identidad visual", "kind": "tarea", "due_on": None},
]


def test_max_zero_means_nothing_should_come_out() -> None:
    assert evaluate([], {"max": 0}).passed
    res = evaluate(_TAREAS, {"max": 0})
    assert not res.passed
    assert "debía sacar nada y sacó 2" in res.reasons[0]
    assert "Publicar la lista de tareas" in res.reasons[0]  # el fallo se lee sin volver a correr


def test_min_requires_something() -> None:
    assert evaluate(_TAREAS, {"min": 1}).passed
    assert not evaluate([], {"min": 1}).passed


def test_some_and_none_patterns() -> None:
    expect = {"some": [{"title": "publicar.*lista"}], "none": [{"title": "identidad visual"}]}
    res = evaluate(_TAREAS, expect)
    assert not res.passed and len(res.reasons) == 1 and "no debía haber" in res.reasons[0]
    assert evaluate(_TAREAS[:1], expect).passed
    assert not evaluate(_TAREAS[1:], {"some": [{"title": "publicar"}]}).passed


def test_a_pattern_needs_all_its_fields() -> None:
    items = [{"title": "Pagar la matrícula", "kind": "hecha"}]
    assert evaluate(items, {"none": [{"title": "matricula", "kind": "^tarea$"}]}).passed
    assert not evaluate(items, {"none": [{"title": "matricula", "kind": "hecha"}]}).passed


def test_matching_ignores_case_and_accents() -> None:
    items = [{"title": "Verificación del ACCESO"}]
    assert evaluate(items, {"some": [{"title": "verificacion del acceso"}]}).passed
    assert evaluate(items, {"some": [{"title": "VERIFICACIÓN"}]}).passed


def test_star_searches_the_whole_item_and_non_string_fields() -> None:
    items = [{"title": "Cita", "starts_on": "2026-10-01", "source_inbox_ids": [42], "amount": 40}]
    assert evaluate(items, {"some": [{"*": "2026-10-01"}]}).passed
    assert evaluate(items, {"some": [{"amount": "^40$"}]}).passed
    assert evaluate(items, {"some": [{"source_inbox_ids": "42"}]}).passed
    assert not evaluate(items, {"some": [{"falta": "x"}]}).passed  # campo ausente no coincide


def test_verdict_for_the_gate() -> None:
    assert evaluate([{"verdict": "relevant"}], {"verdict": "relevant"}).passed
    res = evaluate([{"verdict": "not_relevant"}], {"verdict": "relevant"})
    assert not res.passed and "not_relevant" in res.reasons[0]
    assert not evaluate([], {"verdict": "relevant"}).passed  # sin veredicto no es «pasa»


def test_a_single_pattern_without_the_list_is_accepted() -> None:
    assert evaluate(_TAREAS, {"some": {"title": "publicar"}}).passed


@pytest.mark.parametrize(
    "expect",
    [
        {},
        {"algo": 1},
        {"max": -1},
        {"max": "0"},
        {"some": [{}]},
        {"some": "publicar"},
        {"none": [{"title": "("}]},
        {"verdict": 1},
    ],
)
def test_a_badly_written_case_is_an_error_not_a_pass(expect: dict[str, object]) -> None:
    with pytest.raises(ExpectError):
        validate_expect(expect)
    with pytest.raises(ExpectError):
        evaluate(_TAREAS, expect)


def test_label_of_picks_something_readable() -> None:
    assert label_of({"title": "  Pagar  "}) == "Pagar"
    assert label_of({"counterparty": "Nubix", "amount": 5}) == "Nubix"
    assert label_of({"amount": 5}) == '{"amount": 5}'
