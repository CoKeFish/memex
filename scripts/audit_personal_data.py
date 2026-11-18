"""Guarda de datos reales: el árbol versionado no puede nombrar nada que memex conozca de verdad.

La lista externa (`check_personal_data.py`) solo frena lo que alguien se acordó de anotar. Esta
compara el repositorio contra la propia base: los nombres de fichas, chats, asuntos, eventos,
tareas, lugares y contrapartes, los identificadores (correos, teléfonos, usuarios) y, al revés,
los números largos y códigos que aparecen en ejemplos y existen en mensajes reales. Así un ejemplo
copiado de un caso real se ve antes de publicarlo, aunque nadie lo haya puesto en una lista.

Uso:
  python scripts/audit_personal_data.py            # todo el árbol (lo que corre en pre-push)
  python scripts/audit_personal_data.py --quiet    # solo el total

Lo que se acepta a propósito (marcas con las que el producto se integra, frases comunes que
coinciden con un título real) va en la lista de permitidos, también FUERA del repo:
`$MEMEX_PERSONAL_ALLOWLIST` o `~/.memex/personal-allowlist.txt`, un término por línea.

Sin base a la mano (otra máquina, CI) avisa y deja pasar: la guarda es del dueño, no del proyecto.
Con hallazgos imprime `archivo:línea: [categoría] término` y sale 1.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from memex.privacy import find_real_terms, load_allowlist

SKIP_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".woff",
    ".woff2",
    ".ttf",
    ".lock",
    ".jar",
    ".svg",
}
SKIP_NAMES = {"package-lock.json"}

#: (categoría, consulta de una columna de texto, largo mínimo, palabras mínimas).
_NAME_QUERIES: tuple[tuple[str, str, int, int], ...] = (
    ("persona", "SELECT display_name FROM mod_identidades WHERE kind = 'persona'", 8, 2),
    (
        "persona",
        "SELECT unnest(aliases) FROM mod_identidades WHERE kind = 'persona'",
        8,
        2,
    ),
    ("organización", "SELECT display_name FROM mod_identidades WHERE kind <> 'persona'", 6, 1),
    ("organización", "SELECT unnest(aliases) FROM mod_identidades WHERE kind <> 'persona'", 6, 1),
    ("identificador", "SELECT value FROM mod_identidades_identifiers", 6, 1),
    (
        "chat",
        "SELECT DISTINCT payload->>'chat_title' FROM inbox WHERE payload ? 'chat_title'",
        8,
        1,
    ),
    ("asunto", "SELECT name FROM mod_asuntos", 10, 1),
    ("asunto", "SELECT unnest(aliases) FROM mod_asuntos", 10, 1),
    ("evento", "SELECT DISTINCT title FROM mod_calendar_consolidated", 12, 1),
    ("lugar de un evento", "SELECT DISTINCT location FROM mod_calendar_consolidated", 12, 1),
    ("lugar", "SELECT name FROM geo_places", 8, 1),
    ("dirección", "SELECT formatted_address FROM geo_places", 10, 1),
    ("tarea", "SELECT DISTINCT title FROM mod_tareas", 14, 1),
    ("contraparte", "SELECT DISTINCT counterparty FROM mod_finance_consolidated", 6, 1),
)

_NUMBER = re.compile(r"(?<!\d)\d{9,20}(?!\d)")
_CODE = re.compile(
    r"(?<![A-Za-z0-9])(?=[A-Z0-9]{0,9}\d)(?=[A-Z0-9]{0,9}[A-Z])[A-Z0-9]{6,10}(?![A-Za-z0-9])"
)


def tracked_files() -> list[str]:
    res = subprocess.run(["git", "ls-files"], check=True, capture_output=True, text=True)
    return [line for line in res.stdout.splitlines() if line]


def _read(path: str) -> str | None:
    p = Path(path)
    if not p.is_file() or p.suffix.lower() in SKIP_SUFFIXES or p.name in SKIP_NAMES:
        return None
    try:
        return p.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def real_terms(conn: object) -> dict[str, str]:
    """término → categoría, de lo que la base conoce (ya sin lo demasiado corto para ser señal)."""
    out: dict[str, str] = {}
    for category, query, min_len, min_words in _NAME_QUERIES:
        for (value,) in conn.execute(text(query)):  # type: ignore[attr-defined]
            term = " ".join(str(value or "").split())
            if len(term) >= min_len and len(term.split()) >= min_words:
                out.setdefault(term, category)
    return out


def real_numbers(conn: object, candidates: set[str]) -> set[str]:
    """De los números y códigos de los ejemplos, los que aparecen en un mensaje real."""
    found: set[str] = set()
    for cand in sorted(candidates):
        hit = conn.execute(  # type: ignore[attr-defined]
            text("SELECT 1 FROM inbox WHERE position(:t in payload::text) > 0 LIMIT 1"), {"t": cand}
        ).first()
        if hit is not None:
            found.add(cand)
    return found


def main(argv: list[str]) -> int:
    try:
        from memex.db import connection

        with connection() as conn:
            terms = real_terms(conn)
            files = {p: t for p in tracked_files() if (t := _read(p)) is not None}
            candidates = {m for t in files.values() for m in _NUMBER.findall(t) + _CODE.findall(t)}
            numbers = real_numbers(conn, candidates)
    except (SQLAlchemyError, OSError, ValueError) as e:
        print(f"audit_personal_data: sin base a la mano ({type(e).__name__}); nada que comprobar")
        return 0

    allowed = load_allowlist()
    wanted = {t: c for t, c in terms.items() if t.lower() not in allowed}
    wanted.update({n: "número o código" for n in numbers if n.lower() not in allowed})
    hits: list[str] = []
    for path, body in files.items():
        hits.extend(
            f"{path}:{line}: [{wanted[term]}] {term}"
            for line, term in find_real_terms(body, wanted)
        )
    if not hits:
        return 0
    if "--quiet" not in argv:
        print("Datos reales en el árbol (comparado contra la base):", file=sys.stderr)
        for h in hits:
            print("  " + h, file=sys.stderr)
    print(
        f"{len(hits)} hallazgo(s). Reemplazá por datos ficticios, o agregá el término a la lista "
        "de permitidos si es una marca con la que el producto se integra o una frase común.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
