"""trazabilidad: cuándo se vio cada fuente por última vez y los turnos del asistente

Revision ID: 0128_trazabilidad
Revises: 0127_asuntos_relacionado
Create Date: 2026-10-19

Dos huecos que salieron el mismo día:
- El cliente de Outlook se cayó 5 días sin que nada avisara: solo reporta corridas cuando trae
  correos, así que «no llegó nada» no se distinguía de «está apagado». `sources.last_seen_at`
  lo marca cada vez que un cliente externo se reporta (aunque no traiga nada).
- Diez eventos aparecieron en el calendario sin rastro de quién los pidió ni por qué.
  `assistant_turns` guarda cada turno del asistente (qué se le dijo, con qué pantalla, qué
  contestó, qué propuso y qué se ejecutó), y lo que se crea desde un turno lleva
  `metadata.origen = 'asistente:<id>'`.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0128_trazabilidad"
down_revision: str | None = "0127_asuntos_relacionado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE sources ADD COLUMN last_seen_at TIMESTAMPTZ")
    op.execute(
        """
        CREATE TABLE assistant_turns (
            id           BIGSERIAL PRIMARY KEY,
            user_id      BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            chat_id      BIGINT NOT NULL,
            canal        TEXT NOT NULL,
            kind         TEXT NOT NULL,
            texto        TEXT NOT NULL DEFAULT '',
            contexto     TEXT NOT NULL DEFAULT '',
            respuesta    TEXT NOT NULL DEFAULT '',
            propuestos   JSONB NOT NULL DEFAULT '[]'::jsonb,
            ejecutados   JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    op.execute("CREATE INDEX assistant_turns_user_ts ON assistant_turns (user_id, created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE assistant_turns")
    op.execute("ALTER TABLE sources DROP COLUMN last_seen_at")
