"""Perfil del dueño: cómo se llama la persona que lee (para que los modelos sepan quién es)

Revision ID: 0120_owner_profile
Revises: 0119_evals

Auditoría del 2026-10-01: en un acta con responsables por nombre, el extractor de tareas no pudo
saber cuál de los nombres era el dueño. Descartó la tarea suya («algo que debe hacer OTRA persona
nombrada») y, en la transcripción —donde nadie dice de quién es cada cosa—, tomó como suyas las
de los demás. En los chats el mensaje propio va marcado («yo (la propia persona)»), pero cuando
OTRO lo nombra, o el texto es un documento, no había forma de reconocerlo: `users.display_name`
es «default» y no existe una identidad marcada como propia.

`owner_profiles` guarda cómo lo nombran (nombre completo, nombre corto, apodos) y, opcional, unas
líneas sobre él. Es un dato del dueño: vive en la base y se inyecta en el CONTENIDO de cada
llamada, nunca en los prompts del repo (que es público y no lleva datos personales).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0120_owner_profile"
down_revision: str | None = "0119_evals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE owner_profiles (
            user_id    BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            -- Cómo lo nombran, del más usado al menos: nombre, apodos, nombre completo.
            names      TEXT[] NOT NULL DEFAULT '{}',
            -- Unas líneas libres que ayudan a interpretar (a qué se dedica, con quién trabaja).
            about      TEXT NOT NULL DEFAULT '',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS owner_profiles;")
