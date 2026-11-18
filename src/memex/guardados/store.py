"""La tabla `guardados`: guardar lo compartido, listarlo, marcarlo visto, borrarlo."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from memex.guardados.pagina import Pagina, clave, partir, sitio_de

ESTADOS = ("por_revisar", "visto")

_COLS = "id, url, texto, titulo, sitio, descripcion, lectura, estado, origen, created_at, visto_at"


def guardar(
    conn: Connection, user_id: int, texto: str, *, titulo: str = "", origen: str = "app"
) -> tuple[dict[str, Any], bool]:
    """Guarda un texto compartido (con o sin enlace). Devuelve la fila y si es nueva: el mismo
    enlace mandado dos veces es uno solo, que vuelve a «por revisar» y sube al principio."""
    c = partir(texto)
    if c.url is None and not c.nota and not titulo.strip():
        raise ValueError("no hay nada que guardar")
    if c.url is None:
        row = (
            conn.execute(
                text(
                    f"""
                INSERT INTO guardados (user_id, texto, titulo, origen)
                VALUES (:u, :t, :ti, :o) RETURNING {_COLS}
                """
                ),
                {"u": user_id, "t": c.nota, "ti": titulo.strip(), "o": origen},
            )
            .mappings()
            .one()
        )
        return dict(row), True
    k = clave(c.url)
    previo = conn.execute(
        text("SELECT id FROM guardados WHERE user_id = :u AND url_clave = :k"),
        {"u": user_id, "k": k},
    ).scalar_one_or_none()
    if previo is not None:
        row = (
            conn.execute(
                text(
                    f"""
                UPDATE guardados
                SET estado = 'por_revisar', visto_at = NULL, created_at = NOW(),
                    texto = CASE WHEN :t <> '' THEN :t ELSE texto END
                WHERE id = :id RETURNING {_COLS}
                """
                ),
                {"id": previo, "t": c.nota},
            )
            .mappings()
            .one()
        )
        return dict(row), False
    row = (
        conn.execute(
            text(
                f"""
            INSERT INTO guardados (user_id, url, url_clave, texto, titulo, sitio, lectura, origen)
            VALUES (:u, :url, :k, :t, :ti, :s, 'pendiente', :o) RETURNING {_COLS}
            """
            ),
            {
                "u": user_id,
                "url": c.url,
                "k": k,
                "t": c.nota,
                "ti": titulo.strip(),
                "s": sitio_de(c.url),
                "o": origen,
            },
        )
        .mappings()
        .one()
    )
    return dict(row), True


def completar(conn: Connection, guardado_id: int, pagina: Pagina | None) -> None:
    """Anota lo que se leyó de la página. El título que mandó la app al compartir no se pisa
    con uno vacío; el de la página sí reemplaza al de la app (suele ser más completo)."""
    if pagina is None:
        conn.execute(
            text("UPDATE guardados SET lectura = 'fallo' WHERE id = :id"), {"id": guardado_id}
        )
        return
    conn.execute(
        text(
            """
            UPDATE guardados
            SET lectura = 'leida',
                titulo = CASE WHEN :ti <> '' THEN :ti ELSE titulo END,
                sitio = CASE WHEN :s <> '' THEN :s ELSE sitio END,
                descripcion = :d
            WHERE id = :id
            """
        ),
        {"id": guardado_id, "ti": pagina.titulo, "s": pagina.sitio, "d": pagina.descripcion},
    )


def listar(
    conn: Connection,
    user_id: int,
    *,
    estado: str | None = "por_revisar",
    q: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Los guardados, lo más reciente primero. `estado=None` trae todos; `q` busca la palabra en
    el título, la descripción, la nota, el sitio y el enlace."""
    where = ["user_id = :u"]
    params: dict[str, Any] = {"u": user_id, "n": limit}
    if estado is not None:
        if estado not in ESTADOS:
            raise ValueError(f"estado inválido: {estado}")
        where.append("estado = :e")
        params["e"] = estado
    if q and q.strip():
        where.append(
            "(titulo ILIKE :q OR descripcion ILIKE :q OR texto ILIKE :q OR sitio ILIKE :q "
            "OR url ILIKE :q)"
        )
        escapado = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params["q"] = f"%{escapado}%"
    rows = conn.execute(
        text(
            f"SELECT {_COLS} FROM guardados WHERE {' AND '.join(where)} "
            "ORDER BY created_at DESC, id DESC LIMIT :n"
        ),
        params,
    ).mappings()
    return [dict(r) for r in rows]


def cuenta(conn: Connection, user_id: int) -> dict[str, int]:
    rows = conn.execute(
        text("SELECT estado, COUNT(*) FROM guardados WHERE user_id = :u GROUP BY estado"),
        {"u": user_id},
    ).all()
    por = {str(r[0]): int(r[1]) for r in rows}
    return {e: por.get(e, 0) for e in ESTADOS}


def marcar(conn: Connection, user_id: int, guardado_id: int, estado: str) -> bool:
    if estado not in ESTADOS:
        raise ValueError(f"estado inválido: {estado}")
    r = conn.execute(
        text(
            """
            UPDATE guardados
            SET estado = :e, visto_at = CASE WHEN :e = 'visto' THEN NOW() ELSE NULL END
            WHERE id = :id AND user_id = :u
            """
        ),
        {"e": estado, "id": guardado_id, "u": user_id},
    )
    return bool(r.rowcount)


def borrar(conn: Connection, user_id: int, guardado_id: int) -> bool:
    r = conn.execute(
        text("DELETE FROM guardados WHERE id = :id AND user_id = :u"),
        {"id": guardado_id, "u": user_id},
    )
    return bool(r.rowcount)


__all__ = [
    "ESTADOS",
    "borrar",
    "completar",
    "cuenta",
    "guardar",
    "listar",
    "marcar",
]
