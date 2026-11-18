"""inventario: lo que hay en casa (cocina, armario, baño…) y qué toca comprar

Revision ID: 0134_inventario
Revises: 0133_guardados
Create Date: 2026-11-15

El dueño quiere llevar el inventario de sus cosas, por lugar, para saber qué comprar y cuándo.
La parte general es una sola tabla: una cosa tiene nombre, lugar y un estado en palabras (hay,
queda poco, falta). Lo demás es opcional y por cosa: la cantidad y el punto en que toca comprar,
cuánto suele durar, y un `detalle` libre (talla, marca, vencimiento) para lo que solo aplica a
algunas. `inventario_compras` guarda cuándo se repuso cada cosa: de esas fechas sale cuánto dura
cuando nadie lo declaró.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0134_inventario"
down_revision: str | None = "0133_guardados"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE inventario_cosas (
            id             BIGSERIAL PRIMARY KEY,
            user_id        BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            nombre         TEXT NOT NULL,
            nombre_clave   TEXT NOT NULL,
            lugar          TEXT NOT NULL DEFAULT '',
            lugar_clave    TEXT NOT NULL DEFAULT '',
            estado         TEXT NOT NULL DEFAULT 'hay'
                           CHECK (estado IN ('hay', 'poco', 'falta')),
            cantidad       NUMERIC,
            unidad         TEXT NOT NULL DEFAULT '',
            minimo         NUMERIC,
            dura_dias      INTEGER CHECK (dura_dias > 0),
            repuesto_at    TIMESTAMPTZ,
            posponer_hasta DATE,
            detalle        JSONB NOT NULL DEFAULT '{}'::jsonb,
            nota           TEXT NOT NULL DEFAULT '',
            origen         TEXT NOT NULL DEFAULT 'app',
            created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX inventario_cosas_unica "
        "ON inventario_cosas (user_id, lugar_clave, nombre_clave)"
    )
    op.execute(
        """
        CREATE TABLE inventario_compras (
            id        BIGSERIAL PRIMARY KEY,
            cosa_id   BIGINT NOT NULL REFERENCES inventario_cosas(id) ON DELETE CASCADE,
            at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            cantidad  NUMERIC,
            origen    TEXT NOT NULL DEFAULT 'app'
        )
        """
    )
    op.execute("CREATE INDEX inventario_compras_cosa ON inventario_compras (cosa_id, at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS inventario_compras")
    op.execute("DROP TABLE IF EXISTS inventario_cosas")
