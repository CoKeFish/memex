"""inventario: los campos de una colección tienen tipo (texto o fecha)

Revision ID: 0137_inventario_tipo_de_campo
Revises: 0136_inventario_sin_estado
Create Date: 2026-11-15

Para registrar cuándo se leyó un libro o se vio una película el dueño pidió campos de fecha. Los
campos de una colección eran una lista de nombres; pasan a ser una lista de {nombre, tipo}. Los
que ya existían quedan como texto. El valor de un campo de fecha se guarda como AAAA-MM-DD.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0137_inventario_tipo_de_campo"
down_revision: str | None = "0136_inventario_sin_estado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE inventario_colecciones c
        SET campos = (
            SELECT jsonb_agg(jsonb_build_object('nombre', t.v, 'tipo', 'texto') ORDER BY t.ord)
            FROM jsonb_array_elements_text(c.campos) WITH ORDINALITY AS t(v, ord)
        )
        WHERE jsonb_typeof(c.campos -> 0) = 'string'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE inventario_colecciones c
        SET campos = (
            SELECT jsonb_agg(t.v ->> 'nombre' ORDER BY t.ord)
            FROM jsonb_array_elements(c.campos) WITH ORDINALITY AS t(v, ord)
        )
        WHERE jsonb_typeof(c.campos -> 0) = 'object'
        """
    )
