"""guardados: enlaces y notas que la persona manda desde el celular para revisar después

Revision ID: 0133_guardados
Revises: 0132_assistant_sessions
Create Date: 2026-11-13

El dueño ve una herramienta o un post que le interesa y quiere mandarlo a un lugar desde el menú
Compartir del celular, sin decidir nada más. No es una tarea ni un asunto: es material para tener
presente. Esta tabla guarda cada cosa tal como llegó (el enlace, el texto que la acompañaba) y lo
que el sistema leyó de la página (título, sitio, descripción). A propósito no tiene temas ni
vínculo con asuntos: primero se usa, después se decide cómo organizar.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0133_guardados"
down_revision: str | None = "0132_assistant_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE guardados (
            id          BIGSERIAL PRIMARY KEY,
            user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            url         TEXT,
            url_clave   TEXT,
            texto       TEXT NOT NULL DEFAULT '',
            titulo      TEXT NOT NULL DEFAULT '',
            sitio       TEXT NOT NULL DEFAULT '',
            descripcion TEXT NOT NULL DEFAULT '',
            lectura     TEXT NOT NULL DEFAULT 'sin_enlace'
                        CHECK (lectura IN ('sin_enlace', 'pendiente', 'leida', 'fallo')),
            estado      TEXT NOT NULL DEFAULT 'por_revisar'
                        CHECK (estado IN ('por_revisar', 'visto')),
            origen      TEXT NOT NULL DEFAULT 'app',
            created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            visto_at    TIMESTAMPTZ
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX guardados_url ON guardados (user_id, url_clave) "
        "WHERE url_clave IS NOT NULL"
    )
    op.execute("CREATE INDEX guardados_lista ON guardados (user_id, estado, created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS guardados")
