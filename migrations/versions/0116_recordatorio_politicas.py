"""Política de recordatorio por elemento: «esto recuérdamelo cada N días» / «no antes de <fecha>».

Revision ID: 0116_recordatorio_politicas
Revises: 0115_prompt_overrides

El dueño (2026-09-28): «falta algo para silenciar, por ejemplo lo de la condonación y otras cosas
que de momento no puedo hacer nada, quizás agregar la frecuencia con la que recuerda». Silenciar un
asunto lo cierra; esto es más suave: el asunto (o la tarea, o el pago) sigue vivo, pero el resumen
matutino lo menciona con la frecuencia que el dueño fijó, o no antes de una fecha. Una tabla para
las tres clases de cosas que el resumen lista, así la regla es una sola (`memex.notifications.
recordatorios`). Los plazos concretos (vence hoy / en N días) no se tocan: eso se avisa siempre.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0116_recordatorio_politicas"
down_revision: str | None = "0115_prompt_overrides"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE recordatorio_politicas (
            user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind       TEXT NOT NULL CHECK (kind IN ('asunto', 'tarea', 'pago')),
            item_id    BIGINT NOT NULL,
            cada_dias  INT CHECK (cada_dias IS NULL OR cada_dias >= 1),
            desde      DATE,
            nota       TEXT NOT NULL DEFAULT '',
            set_on     DATE NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, kind, item_id),
            CHECK (cada_dias IS NOT NULL OR desde IS NOT NULL)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS recordatorio_politicas")
