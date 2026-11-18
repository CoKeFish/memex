"""chats_conocidos: los grupos de Telegram y WhatsApp que memex ya vio, y qué decidió el dueño

Revision ID: 0130_chats_conocidos
Revises: 0129_respuestas
Create Date: 2026-10-20

El dueño entró al grupo del viaje a Lisboa, ahí pidieron llenar un formulario y memex no se enteró:
solo lee los chats elegidos a mano y nada avisaba de un grupo nuevo. Esta tabla guarda cada grupo
visto por cuenta. La primera pasada de una cuenta los anota como `previo` (no se avisa de lo que ya
estaba); un grupo que aparece después queda `pendiente` hasta que el dueño elige `cercano`
(se registra en modo íntimo), `abierto` (modo anuncios) o `no`.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0130_chats_conocidos"
down_revision: str | None = "0129_respuestas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE chats_conocidos (
            id          BIGSERIAL PRIMARY KEY,
            user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            account_id  BIGINT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            plataforma  TEXT NOT NULL CHECK (plataforma IN ('telegram', 'whatsapp')),
            chat_id     TEXT NOT NULL,
            nombre      TEXT NOT NULL DEFAULT '',
            decision    TEXT NOT NULL DEFAULT 'pendiente'
                        CHECK (decision IN ('previo', 'pendiente', 'cercano', 'abierto', 'no')),
            visto_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            decidido_at TIMESTAMPTZ,
            UNIQUE (account_id, chat_id)
        )
        """
    )
    op.execute("CREATE INDEX chats_conocidos_pendientes ON chats_conocidos (user_id, decision)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS chats_conocidos")
