"""Perfil del dueño: quién es «la persona» para los modelos.

Los prompts hablan de «la persona que lee» sin saber cómo se llama. En un chat alcanza con marcar
el mensaje propio; pero cuando OTRO la nombra («Rodri, ¿tienes el archivo?»), o el texto es un
acta con responsables por nombre, el modelo no puede saber cuál de los nombres es ella. Resultado
medido (2026-10-01): descartó la tarea del dueño por creerla de otro, y tomó las de otros como
suyas.

El perfil (cómo la nombran + unas líneas opcionales) vive en la base (`owner_profiles`, 0120) y
`owner_block` lo convierte en un bloque que va en el CONTENIDO de cada llamada. Nunca en un prompt
del repo: el código es público y no lleva datos personales.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.db import connection

#: Tope de nombres y de texto libre: es contexto, no una biografía (se paga en cada llamada).
MAX_NAMES = 8
MAX_ABOUT_CHARS = 600


@dataclass(frozen=True)
class OwnerProfile:
    names: tuple[str, ...] = ()
    about: str = ""

    @property
    def empty(self) -> bool:
        return not self.names and not self.about.strip()


def _clean_names(names: Sequence[str]) -> tuple[str, ...]:
    """Sin vacíos ni repetidos (comparando sin mayúsculas), en el orden dado."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in names:
        name = " ".join(str(raw).split())
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return tuple(out)


def get_profile(conn: Connection, user_id: int) -> OwnerProfile:
    row = conn.execute(
        text("SELECT names, about FROM owner_profiles WHERE user_id = :u"), {"u": user_id}
    ).first()
    if row is None:
        return OwnerProfile()
    return OwnerProfile(names=tuple(str(n) for n in (row[0] or [])), about=str(row[1] or ""))


def set_profile(
    conn: Connection,
    user_id: int,
    *,
    names: Sequence[str] | None = None,
    about: str | None = None,
) -> OwnerProfile:
    """Guarda el perfil; `None` deja ese campo como estaba. `ValueError` si se pasa de los topes."""
    current = get_profile(conn, user_id)
    new_names = current.names if names is None else _clean_names(names)
    new_about = current.about if about is None else about.strip()
    if len(new_names) > MAX_NAMES:
        raise ValueError(f"a lo sumo {MAX_NAMES} nombres")
    if len(new_about) > MAX_ABOUT_CHARS:
        raise ValueError(f"el texto libre admite hasta {MAX_ABOUT_CHARS} caracteres")
    conn.execute(
        text(
            """
            INSERT INTO owner_profiles (user_id, names, about) VALUES (:u, :names, :about)
            ON CONFLICT (user_id) DO UPDATE SET
              names = EXCLUDED.names, about = EXCLUDED.about, updated_at = NOW()
            """
        ),
        {"u": user_id, "names": list(new_names), "about": new_about},
    )
    return OwnerProfile(names=new_names, about=new_about)


def owner_block(profile: OwnerProfile) -> str:
    """El bloque que se antepone al contenido de una llamada. '' si no hay perfil (nada cambia)."""
    if profile.empty:
        return ""
    lines = ["QUIÉN LEE (la persona dueña de estos mensajes):"]
    if profile.names:
        first, rest = profile.names[0], profile.names[1:]
        also = f" También la nombran: {', '.join(rest)}." if rest else ""
        lines.append(
            f"- Se llama {first}.{also} Cuando un texto nombra a alguien así, habla de ELLA: "
            "lo que se le asigna, pide o atribuye con ese nombre es suyo. Cualquier OTRO nombre "
            "es otra persona, y lo que se le asigna a otra persona no es de ella."
        )
    if profile.about.strip():
        lines.append(f"- {profile.about.strip()}")
    return "\n".join(lines) + "\n\n"


def owner_context(user_id: int) -> str:
    """`owner_block` del usuario, abriendo su propia conexión (para quien no tiene una a mano)."""
    with connection() as conn:
        return owner_block(get_profile(conn, user_id))
