"""inventario: las cosas viven en colecciones, y cada colección define sus estados y sus campos

Revision ID: 0135_inventario_colecciones
Revises: 0134_inventario
Create Date: 2026-11-15

La primera versión agrupaba por «lugar» (un texto en cada cosa) y traía tres estados fijos para
todo. El dueño lo corrigió: lo general es la colección, la cosa y el estado; cuáles son los estados
depende de la colección (los de la cocina no son los del armario), igual que los campos propios de
sus cosas. Por eso la colección pasa a ser una fila con sus estados (`inventario_estados`: nombre,
orden y si ese estado manda la cosa a la lista de compras) y sus campos (una lista de nombres).

Lo que ya estuviera anotado se conserva: cada lugar pasa a ser una colección con los tres estados
de antes, y sus campos son los detalles que sus cosas ya tenían.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0135_inventario_colecciones"
down_revision: str | None = "0134_inventario"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE inventario_colecciones (
            id           BIGSERIAL PRIMARY KEY,
            user_id      BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            nombre       TEXT NOT NULL,
            nombre_clave TEXT NOT NULL,
            campos       JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (user_id, nombre_clave)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE inventario_estados (
            id           BIGSERIAL PRIMARY KEY,
            coleccion_id BIGINT NOT NULL REFERENCES inventario_colecciones(id) ON DELETE CASCADE,
            nombre       TEXT NOT NULL,
            nombre_clave TEXT NOT NULL,
            comprar      BOOLEAN NOT NULL DEFAULT FALSE,
            orden        INTEGER NOT NULL,
            UNIQUE (coleccion_id, nombre_clave)
        )
        """
    )
    # Lo ya anotado: un lugar = una colección (lo que no tenía lugar va a «General»).
    op.execute(
        """
        INSERT INTO inventario_colecciones (user_id, nombre, nombre_clave)
        SELECT DISTINCT ON (user_id, clave) user_id, nombre, clave
        FROM (
            SELECT user_id, id,
                   CASE WHEN lugar_clave = '' THEN 'General' ELSE lugar END AS nombre,
                   CASE WHEN lugar_clave = '' THEN 'general' ELSE lugar_clave END AS clave
            FROM inventario_cosas
        ) x
        ORDER BY user_id, clave, id
        """
    )
    op.execute(
        """
        INSERT INTO inventario_estados (coleccion_id, nombre, nombre_clave, comprar, orden)
        SELECT c.id, e.nombre, e.clave, e.comprar, e.orden
        FROM inventario_colecciones c
        CROSS JOIN (VALUES ('Hay', 'hay', FALSE, 0),
                           ('Queda poco', 'queda poco', TRUE, 1),
                           ('Falta', 'falta', TRUE, 2)) AS e(nombre, clave, comprar, orden)
        """
    )
    op.execute(
        """
        ALTER TABLE inventario_cosas
            ADD COLUMN coleccion_id BIGINT REFERENCES inventario_colecciones(id) ON DELETE CASCADE,
            ADD COLUMN estado_id BIGINT REFERENCES inventario_estados(id)
        """
    )
    op.execute(
        """
        UPDATE inventario_cosas x SET coleccion_id = c.id
        FROM inventario_colecciones c
        WHERE c.user_id = x.user_id
          AND c.nombre_clave = CASE WHEN x.lugar_clave = '' THEN 'general' ELSE x.lugar_clave END
        """
    )
    op.execute(
        """
        UPDATE inventario_cosas x SET estado_id = e.id
        FROM inventario_estados e
        WHERE e.coleccion_id = x.coleccion_id
          AND e.nombre_clave = CASE x.estado WHEN 'hay' THEN 'hay'
                                             WHEN 'poco' THEN 'queda poco'
                                             ELSE 'falta' END
        """
    )
    op.execute(
        """
        UPDATE inventario_colecciones c SET campos = COALESCE(
            (SELECT jsonb_agg(DISTINCT k)
             FROM inventario_cosas x, jsonb_object_keys(x.detalle) AS k
             WHERE x.coleccion_id = c.id),
            '[]'::jsonb)
        """
    )
    op.execute("DROP INDEX inventario_cosas_unica")
    op.execute(
        """
        ALTER TABLE inventario_cosas
            ALTER COLUMN coleccion_id SET NOT NULL,
            ALTER COLUMN estado_id SET NOT NULL,
            DROP COLUMN lugar,
            DROP COLUMN lugar_clave,
            DROP COLUMN estado
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX inventario_cosas_unica "
        "ON inventario_cosas (coleccion_id, nombre_clave)"
    )
    op.execute("CREATE INDEX inventario_cosas_usuario ON inventario_cosas (user_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS inventario_cosas_unica")
    op.execute("DROP INDEX IF EXISTS inventario_cosas_usuario")
    op.execute(
        """
        ALTER TABLE inventario_cosas
            ADD COLUMN lugar TEXT NOT NULL DEFAULT '',
            ADD COLUMN lugar_clave TEXT NOT NULL DEFAULT '',
            ADD COLUMN estado TEXT NOT NULL DEFAULT 'hay'
                CHECK (estado IN ('hay', 'poco', 'falta'))
        """
    )
    op.execute(
        """
        UPDATE inventario_cosas x
        SET lugar = c.nombre, lugar_clave = c.nombre_clave,
            estado = CASE WHEN e.comprar THEN 'falta' ELSE 'hay' END
        FROM inventario_colecciones c, inventario_estados e
        WHERE c.id = x.coleccion_id AND e.id = x.estado_id
        """
    )
    op.execute("ALTER TABLE inventario_cosas DROP COLUMN coleccion_id, DROP COLUMN estado_id")
    op.execute(
        "CREATE UNIQUE INDEX inventario_cosas_unica "
        "ON inventario_cosas (user_id, lugar_clave, nombre_clave)"
    )
    op.execute("DROP TABLE IF EXISTS inventario_estados")
    op.execute("DROP TABLE IF EXISTS inventario_colecciones")
