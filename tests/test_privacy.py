"""Lista externa de datos personales (`memex.privacy`) y la guarda `scripts/check_personal_data.py`:
palabra completa sin distinguir mayúsculas, regex con `re:`, comentarios, y sin archivo → vacía."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from memex.privacy import (
    find_hits,
    find_real_terms,
    load_allowlist,
    load_denylist,
    parse_denylist,
)

LISTA = """
# comentario
Fulanito Pérez
fulanito@example.com
-1001234567890
re:\\b57300\\d{7}\\b
"""


def test_parse_y_hits() -> None:
    rules = parse_denylist(LISTA)
    assert [r.term for r in rules] == [
        "Fulanito Pérez",
        "fulanito@example.com",
        "-1001234567890",
        "re:\\b57300\\d{7}\\b",
    ]
    text = (
        "hola FULANITO PÉREZ\nmail: fulanito@example.com\nchat -1001234567890\nfono 573001234567\n"
    )
    assert find_hits(text, rules) == [
        (1, "Fulanito Pérez"),
        (2, "fulanito@example.com"),
        (3, "-1001234567890"),
        (4, "re:\\b57300\\d{7}\\b"),
    ]
    # palabra completa: «Fulanito Pérezuela» no es «Fulanito Pérez»
    assert find_hits("Fulanito Pérezuela", rules) == []


def test_sin_archivo_lista_vacia(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEMEX_PERSONAL_DENYLIST", str(tmp_path / "no-existe.txt"))
    assert load_denylist() == []


def test_script_falla_con_hallazgos_y_pasa_sin_lista(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = Path(__file__).resolve().parents[1] / "scripts" / "check_personal_data.py"
    lista = tmp_path / "lista.txt"
    lista.write_text("Fulanito Pérez\n", encoding="utf-8")
    sucio = tmp_path / "sucio.md"
    sucio.write_text("Nota sobre Fulanito Pérez.\n", encoding="utf-8")
    limpio = tmp_path / "limpio.md"
    limpio.write_text("Nota sobre una persona.\n", encoding="utf-8")
    # El hijo escribe y el padre lee en la MISMA codificación: sin fijarla, en Windows uno salía
    # en UTF-8 y el otro leía en la de la consola, y el acento del hallazgo no coincidía.
    env = {"MEMEX_PERSONAL_DENYLIST": str(lista), "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run(
        [sys.executable, str(script), str(sucio), str(limpio)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**__import__("os").environ, **env},
    )
    assert r.returncode == 1 and "sucio.md:1: Fulanito Pérez" in r.stderr
    r = subprocess.run(
        [sys.executable, str(script), str(limpio)],
        capture_output=True,
        text=True,
        env={**__import__("os").environ, **env},
    )
    assert r.returncode == 0
    r = subprocess.run(
        [sys.executable, str(script), str(sucio)],
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "MEMEX_PERSONAL_DENYLIST": str(tmp_path / "nada.txt")},
    )
    assert r.returncode == 0 and "sin lista" in r.stderr


def test_terminos_reales_por_palabra_completa() -> None:
    """La guarda contra la base busca nombres enteros: no dentro de otra palabra ni de un correo."""
    texto = (
        "Reunión con Marta Cooperativa\nel martacooperativa.example no cuenta\nMARTA COOPERATIVA"
    )
    assert find_real_terms(texto, ["Marta Cooperativa", "Danilo Salgado", ""]) == [
        (1, "Marta Cooperativa"),
        (3, "Marta Cooperativa"),
    ]
    assert find_real_terms("escribe a ana@example.com", ["example.com"]) == []


def test_lista_de_permitidos(tmp_path: Path) -> None:
    lista = tmp_path / "permitidos.txt"
    lista.write_text(
        "# marcas con las que el producto se integra\nTelegram\n\n  Frase Común  \n", "utf-8"
    )
    assert load_allowlist(lista) == {"telegram", "frase común"}
    assert load_allowlist(tmp_path / "no-existe.txt") == set()
