"""inventario: una colección puede no tener estados, y una cosa puede no tener estado

Revision ID: 0136_inventario_sin_estado
Revises: 0135_inventario_colecciones
Create Date: 2026-11-15

El dueño pidió que una colección nueva empiece en blanco: la abstracción (colección, cosa, estado,
campos) sirve para otros propósitos además de las compras —los libros leídos, las películas
vistas—, así que no puede nacer con estados puestos. Una colección sin estados es una lista; sus
cosas no tienen estado. Y quitar un estado ya no se bloquea: las cosas que estaban en él quedan
sin estado.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0136_inventario_sin_estado"
down_revision: str | None = "0135_inventario_colecciones"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE inventario_cosas ALTER COLUMN estado_id DROP NOT NULL")
    op.execute(
        "ALTER TABLE inventario_cosas DROP CONSTRAINT IF EXISTS inventario_cosas_estado_id_fkey"
    )
    op.execute(
        """
        ALTER TABLE inventario_cosas
            ADD CONSTRAINT inventario_cosas_estado_id_fkey
            FOREIGN KEY (estado_id) REFERENCES inventario_estados(id) ON DELETE SET NULL
        """
    )


def downgrade() -> None:
    # Volver a exigir estado: lo que no lo tenga pasa al primero de su colección; una colección
    # sin estados recibe uno para poder cumplirlo.
    op.execute(
        """
        INSERT INTO inventario_estados (coleccion_id, nombre, nombre_clave, comprar, orden)
        SELECT c.id, 'Hay', 'hay', FALSE, 0
        FROM inventario_colecciones c
        WHERE NOT EXISTS (SELECT 1 FROM inventario_estados e WHERE e.coleccion_id = c.id)
        """
    )
    op.execute(
        """
        UPDATE inventario_cosas x
        SET estado_id = (SELECT e.id FROM inventario_estados e
                         WHERE e.coleccion_id = x.coleccion_id ORDER BY e.orden, e.id LIMIT 1)
        WHERE x.estado_id IS NULL
        """
    )
    op.execute(
        "ALTER TABLE inventario_cosas DROP CONSTRAINT IF EXISTS inventario_cosas_estado_id_fkey"
    )
    op.execute(
        """
        ALTER TABLE inventario_cosas
            ADD CONSTRAINT inventario_cosas_estado_id_fkey
            FOREIGN KEY (estado_id) REFERENCES inventario_estados(id)
        """
    )
    op.execute("ALTER TABLE inventario_cosas ALTER COLUMN estado_id SET NOT NULL")
