"""asistente: conversaciones guardadas (una por chat hasta que el dueño abre otra)

Revision ID: 0132_assistant_sessions
Revises: 0131_tareas_para_evento
Create Date: 2026-11-13

El chat con el asistente vivía en memoria con un tope de 8 turnos: reiniciar el bot lo borraba y
ocho fotos seguidas dejaban la primera fuera del contexto (2026-11-13). Ahora una conversación es
una fila: se mantiene entre reinicios y solo se corta cuando el dueño pide una nueva (`/nuevo`);
puede volver a una anterior (`/retomar`). La conversación ACTUAL de un chat es la de actividad más
reciente. Cuando crece, lo viejo se resume en `summary` (hasta el turno `summary_upto`) y lo
reciente sigue textual. `assistant_turns.undone_at` saca un intercambio del contexto (`/deshacer`)
sin borrar el rastro de lo que pasó. `assistant_turns.notas` guarda lo que el asistente identificó
en ese turno (qué tareas, asuntos o eventos encontró): el usuario no lo ve, y el turno siguiente
lo necesita para no volver a buscar ni dejar cosas afuera.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0132_assistant_sessions"
down_revision: str | None = "0131_tareas_para_evento"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE assistant_sessions (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            canal TEXT NOT NULL,
            chat_id BIGINT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            summary_upto BIGINT,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_active_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    op.execute(
        "CREATE INDEX assistant_sessions_chat "
        "ON assistant_sessions (canal, chat_id, last_active_at DESC)"
    )
    op.execute(
        """
        ALTER TABLE assistant_turns
            ADD COLUMN session_id BIGINT REFERENCES assistant_sessions(id) ON DELETE SET NULL,
            ADD COLUMN undone_at TIMESTAMPTZ,
            ADD COLUMN notas TEXT NOT NULL DEFAULT ''
        """
    )
    op.execute(
        "CREATE INDEX assistant_turns_session ON assistant_turns (session_id, id) "
        "WHERE session_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS assistant_turns_session")
    op.execute(
        "ALTER TABLE assistant_turns "
        "DROP COLUMN notas, DROP COLUMN undone_at, DROP COLUMN session_id"
    )
    op.execute("DROP TABLE assistant_sessions")
