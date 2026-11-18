"""tareas: una tarea puede ser PARA un evento del calendario (preparativo)

Revision ID: 0131_tareas_para_evento
Revises: 0130_chats_conocidos
Create Date: 2026-10-22

«Llevar dos documentos con foto y audífonos de cable al examen» salió del mismo correo que el
examen, pero vivía suelta en Pendientes mientras la tarjeta del examen mostraba un preparativo
inventado por la app (vista previa). El dueño (2026-10-22): los preparativos SON tareas que
pertenecen a eventos; una tarea sin evento (seguridad, responder un correo) sigue siendo tarea.
`calendar_event_id` apunta al CONSOLIDADO del calendario (el id que ven la app y la CLI); si ese
consolidado se funde en otro, se sigue al sobreviviente por el enlace de su ganador. Cuándo avisa
(`metadata.momento`: dia_antes | noche_antes | manana | al_salir) va en metadata.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0131_tareas_para_evento"
down_revision: str | None = "0130_chats_conocidos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE mod_tareas
            ADD COLUMN calendar_event_id BIGINT
                REFERENCES mod_calendar_consolidated(id) ON DELETE SET NULL
        """
    )
    op.execute(
        "CREATE INDEX mod_tareas_para_evento ON mod_tareas (user_id, calendar_event_id) "
        "WHERE calendar_event_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS mod_tareas_para_evento")
    op.execute("ALTER TABLE mod_tareas DROP COLUMN IF EXISTS calendar_event_id")
