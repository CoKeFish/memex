"""Fichas de mensaje y trabajo diferido por falta de cuota.

Revision ID: 0121_inbox_fichas
Revises: 0120_owner_profile

`inbox_fichas`: una ficha por mensaje —de qué asunto es, en pocas palabras— que sale de la misma
llamada de extracción. Es lo que se embebe (`semantic_vectors`, slug `inbox`) para que los jueces
sepan qué comparar con qué (vecinos) en vez de comparar todo contra todo. Medido 2026-10-02 sobre
436 correos reales en 60 asuntos elegidos a mano: con la ficha el modelo incluye entre sus 10
vecinos el 89 % de los relacionados; con el texto crudo, el 85 %; y deja pasar la mitad de
intrusos. Se guarda la ficha además del vector para poder re-embeber al cambiar de modelo y para
auditar qué vio el juez.

`auto_processing.deferred`: los mensajes que el procesamiento automático dejó PENDIENTES porque el
proveedor del que dependen (codex) se quedó sin cuota: `{"inbox_ids": [...], "reason": "...",
"since": "...", "retry_at": "..."}`. No son fallas (no van a `work_item_failures`, no disparan la
alerta de cuota): esperan a que vuelva la cuota y se procesan primero en la siguiente corrida.
Antes, el cliente esperaba hasta 6 horas y, como el planificador hace una cosa a la vez, todo lo
demás se detenía con él.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0121_inbox_fichas"
down_revision: str | None = "0120_owner_profile"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE inbox_fichas (
            user_id      BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            inbox_id     BIGINT PRIMARY KEY REFERENCES inbox(id) ON DELETE CASCADE,
            asunto       TEXT NOT NULL,
            organizacion TEXT NOT NULL DEFAULT '',
            tipo         TEXT NOT NULL DEFAULT '',
            claves       TEXT[] NOT NULL DEFAULT '{}',
            llm_call_id  BIGINT REFERENCES llm_calls(id) ON DELETE SET NULL,
            code_version TEXT,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )
    op.execute("CREATE INDEX inbox_fichas_user_idx ON inbox_fichas (user_id, created_at);")
    op.execute(
        "ALTER TABLE auto_processing ADD COLUMN deferred JSONB NOT NULL DEFAULT '{}'::jsonb;"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE auto_processing DROP COLUMN IF EXISTS deferred;")
    op.execute("DROP TABLE IF EXISTS inbox_fichas;")
