"""respuestas: los mensajes dirigidos a la persona que piden una respuesta, con su borrador

Revision ID: 0129_respuestas
Revises: 0128_trazabilidad
Create Date: 2026-10-20

El hostel de Lisboa mandó la ficha de registro para llenar con los datos del pasaporte y nada en
memex dijo «hay que responder esto». `mod_respuestas` guarda UNA fila por mensaje evaluado (aunque
no pida nada: así no se vuelve a juzgar), qué pide, para cuándo, el borrador de la respuesta y si
ya se respondió (lo detecta solo: la respuesta aparece en Enviados o en el chat).

`borrador_en` registra a dónde se dejó el borrador listo para enviar (Gmail o Outlook) y con qué
referencia; cada cuenta lo deja una sola vez.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0129_respuestas"
down_revision: str | None = "0128_trazabilidad"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE mod_respuestas (
            id              BIGSERIAL PRIMARY KEY,
            user_id         BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            inbox_id        BIGINT NOT NULL REFERENCES inbox(id) ON DELETE CASCADE,
            canal           TEXT NOT NULL CHECK (canal IN ('correo', 'chat')),
            via             TEXT NOT NULL,
            status          TEXT NOT NULL DEFAULT 'pendiente'
                            CHECK (status IN ('pendiente', 'respondida', 'descartada',
                                              'no_requiere')),
            pide            TEXT NOT NULL DEFAULT '',
            plazo           DATE,
            urgencia        TEXT NOT NULL DEFAULT 'normal'
                            CHECK (urgencia IN ('alta', 'normal', 'baja')),
            asunto          TEXT NOT NULL DEFAULT '',
            borrador        TEXT NOT NULL DEFAULT '',
            faltan          JSONB NOT NULL DEFAULT '[]'::jsonb,
            motivo          TEXT NOT NULL DEFAULT '',
            model           TEXT,
            respondida_con  BIGINT REFERENCES inbox(id) ON DELETE SET NULL,
            resuelta_at     TIMESTAMPTZ,
            borrador_en     JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (inbox_id)
        )
        """
    )
    op.execute("CREATE INDEX mod_respuestas_user_status ON mod_respuestas (user_id, status)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS mod_respuestas")
