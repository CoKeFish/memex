"""identidades: la ficha del dueño («soy yo») y datos con nombre en cualquier ficha

Revision ID: 0138_identidades_yo
Revises: 0137_inventario_tipo_de_campo
Create Date: 2026-11-18

El dueño quiere pedirle al asistente (y a otros agentes) «dame mi número» y que se lo den. Sus
datos estaban repartidos en varias fichas del directorio y nada decía cuál de ellas es él.

- `mod_identidades.is_owner`: marca UNA ficha por usuario como la del dueño.
- `mod_identidades_datos`: datos con el nombre que la persona les ponga (etiqueta y valor), para
  lo que no es un teléfono, un correo ni una dirección. Sirve para cualquier ficha; una etiqueta
  no se repite dentro de la misma ficha (comparando sin mayúsculas ni acentos).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0138_identidades_yo"
down_revision: str | None = "0137_inventario_tipo_de_campo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE mod_identidades ADD COLUMN is_owner BOOLEAN NOT NULL DEFAULT FALSE;
        CREATE UNIQUE INDEX mod_identidades_un_dueno ON mod_identidades (user_id) WHERE is_owner;

        CREATE TABLE mod_identidades_datos (
            id          BIGSERIAL PRIMARY KEY,
            user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            identity_id BIGINT NOT NULL REFERENCES mod_identidades(id) ON DELETE CASCADE,
            label       TEXT NOT NULL,
            label_norm  TEXT NOT NULL,
            value       TEXT NOT NULL,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (identity_id, label_norm)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE mod_identidades_datos;
        DROP INDEX mod_identidades_un_dueno;
        ALTER TABLE mod_identidades DROP COLUMN is_owner;
        """
    )
