"""La ficha del dueño («soy yo») y los datos con nombre de una ficha.

Para qué: el dueño no se sabe sus teléfonos ni sus números de documento y quiere pedírselos al
asistente o a cualquier otro agente («dame mi número»). Sus datos estaban repartidos en varias
fichas del directorio y nada decía cuál de ellas es él.

- UNA ficha por usuario lleva la marca `is_owner`. `ficha_del_dueno` la devuelve con lo que sirve
  para contestar: teléfonos, correos, usuarios, direcciones, organizaciones y datos con nombre.
- Los DATOS con nombre (`mod_identidades_datos`) son etiqueta y valor, con el nombre que la
  persona les ponga, para lo que no es un teléfono, un correo ni una dirección. Sirven para
  cualquier ficha, no solo la del dueño. Una etiqueta no se repite dentro de una ficha.

El perfil que reciben los modelos en cada extracción (`core.owner`: cómo la nombran) es otra cosa
y NO lleva estos datos: acá solo se leen cuando alguien los pide.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.modules.identidades.normalize import normalize_match

MAX_LABEL = 80
MAX_VALUE = 2000


class YoError(ValueError):
    """Pedido imposible sobre la ficha del dueño o un dato (se le explica a quien lo pidió)."""


def owner_identity_id(conn: Connection, user_id: int) -> int | None:
    """La ficha marcada como la del dueño; `None` si todavía no se marcó ninguna."""
    row = conn.execute(
        text("SELECT id FROM mod_identidades WHERE user_id = :u AND is_owner"), {"u": user_id}
    ).first()
    return int(row[0]) if row else None


def set_owner(conn: Connection, user_id: int, identity_id: int) -> None:
    """Marca `identity_id` como la ficha del dueño (y se la quita a la que la tuviera). Solo una
    persona puede serlo."""
    kind = conn.execute(
        text("SELECT kind FROM mod_identidades WHERE id = :i AND user_id = :u"),
        {"i": identity_id, "u": user_id},
    ).scalar()
    if kind is None:
        raise YoError(f"no existe la identidad {identity_id}")
    if kind != "persona":
        raise YoError("la ficha del dueño tiene que ser una persona")
    conn.execute(
        text("UPDATE mod_identidades SET is_owner = FALSE WHERE user_id = :u AND is_owner"),
        {"u": user_id},
    )
    conn.execute(
        text("UPDATE mod_identidades SET is_owner = TRUE, updated_at = NOW() WHERE id = :i"),
        {"i": identity_id},
    )


def _existe(conn: Connection, user_id: int, identity_id: int) -> None:
    ok = conn.execute(
        text("SELECT 1 FROM mod_identidades WHERE id = :i AND user_id = :u"),
        {"i": identity_id, "u": user_id},
    ).first()
    if ok is None:
        raise YoError(f"no existe la identidad {identity_id}")


def set_dato(
    conn: Connection, user_id: int, identity_id: int, label: str, value: str
) -> dict[str, Any]:
    """Guarda un dato con nombre en una ficha. Si la etiqueta ya existe (sin mirar mayúsculas ni
    acentos) reemplaza su valor."""
    etiqueta = " ".join(label.split())
    valor = value.strip()
    if not etiqueta or not valor:
        raise YoError("el dato necesita una etiqueta y un valor")
    if len(etiqueta) > MAX_LABEL or len(valor) > MAX_VALUE:
        raise YoError(f"la etiqueta admite {MAX_LABEL} caracteres y el valor {MAX_VALUE}")
    _existe(conn, user_id, identity_id)
    row = (
        conn.execute(
            text(
                """
                INSERT INTO mod_identidades_datos (user_id, identity_id, label, label_norm, value)
                VALUES (:u, :i, :l, :ln, :v)
                ON CONFLICT (identity_id, label_norm) DO UPDATE SET
                  label = EXCLUDED.label, value = EXCLUDED.value, updated_at = NOW()
                RETURNING id, label, value
                """
            ),
            {
                "u": user_id,
                "i": identity_id,
                "l": etiqueta,
                "ln": normalize_match(etiqueta),
                "v": valor,
            },
        )
        .mappings()
        .one()
    )
    return {"id": int(row["id"]), "etiqueta": row["label"], "valor": row["value"]}


def remove_dato(conn: Connection, user_id: int, identity_id: int, label: str) -> bool:
    """Quita el dato con esa etiqueta. `False` si la ficha no lo tenía."""
    res = conn.execute(
        text(
            "DELETE FROM mod_identidades_datos "
            "WHERE user_id = :u AND identity_id = :i AND label_norm = :ln"
        ),
        {"u": user_id, "i": identity_id, "ln": normalize_match(" ".join(label.split()))},
    )
    return bool(res.rowcount)


def datos(conn: Connection, identity_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        text(
            "SELECT id, label, value FROM mod_identidades_datos "
            "WHERE identity_id = :i ORDER BY label_norm"
        ),
        {"i": identity_id},
    ).all()
    return [{"id": int(r[0]), "etiqueta": r[1], "valor": r[2]} for r in rows]


def ficha(conn: Connection, user_id: int, identity_id: int) -> dict[str, Any] | None:
    """Lo que se sabe de una persona, ordenado para contestar una pregunta: cómo se llama, sus
    teléfonos, correos y usuarios, sus direcciones, dónde trabaja o estudia y sus datos con
    nombre. `None` si la ficha no existe."""
    row = (
        conn.execute(
            text(
                """
                SELECT id, display_name, aliases, birthday, notes, is_owner
                  FROM mod_identidades WHERE id = :i AND user_id = :u
                """
            ),
            {"i": identity_id, "u": user_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    idents = conn.execute(
        text(
            "SELECT kind, platform, value FROM mod_identidades_identifiers "
            "WHERE identity_id = :i ORDER BY is_primary DESC, id"
        ),
        {"i": identity_id},
    ).all()
    sitios = conn.execute(
        text(
            "SELECT label, address, country FROM mod_identidades_sites "
            "WHERE identity_id = :i ORDER BY id"
        ),
        {"i": identity_id},
    ).all()
    orgs = conn.execute(
        text(
            """
            SELECT org.display_name, po.role
              FROM mod_identidades_person_orgs po
              JOIN mod_identidades org ON org.id = po.org_id
             WHERE po.user_id = :u AND po.person_id = :i ORDER BY po.id
            """
        ),
        {"u": user_id, "i": identity_id},
    ).all()
    return {
        "id": int(row["id"]),
        "es_el_dueno": bool(row["is_owner"]),
        "nombre": row["display_name"],
        "alias": list(row["aliases"] or ()),
        "cumpleanos": row["birthday"].isoformat() if row["birthday"] else None,
        "notas": row["notes"] or "",
        "telefonos": [v for k, _p, v in idents if k == "phone"],
        "correos": [v for k, _p, v in idents if k == "email"],
        # El usuario de cada plataforma; los ids internos (`platform_id`) no le sirven a nadie.
        "usuarios": [{"plataforma": p, "usuario": v} for k, p, v in idents if k == "handle"],
        "direcciones": [
            {"nombre": lab or "", "direccion": addr or "", "pais": country}
            for lab, addr, country in sitios
        ],
        "organizaciones": [{"nombre": n, "rol": r} for n, r in orgs],
        "datos": [
            {"etiqueta": d["etiqueta"], "valor": d["valor"]} for d in datos(conn, identity_id)
        ],
    }


def ficha_del_dueno(conn: Connection, user_id: int) -> dict[str, Any] | None:
    """La ficha del dueño, o `None` si no se marcó ninguna."""
    owner = owner_identity_id(conn, user_id)
    return ficha(conn, user_id, owner) if owner is not None else None
