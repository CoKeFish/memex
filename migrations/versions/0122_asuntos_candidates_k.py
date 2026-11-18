"""Asignación a asuntos por vecinos: cuántos candidatos ve el modelo por mensaje.

Revision ID: 0122_asuntos_candidates_k
Revises: 0121_inbox_fichas

Hasta ahora el asignador recibía el catálogo ENTERO de asuntos vigentes en cada lote: crece con
cada asunto nuevo y es la forma «todo contra todo» que no escala y que a veces abre un asunto que
ya existía con otro nombre. Ahora ve solo los asuntos vecinos de cada mensaje del lote: los
`candidates_k` más parecidos por vector (ficha del mensaje contra la ficha del asunto) más los
asuntos de sus `candidates_k` mensajes más parecidos. Medido en sombra sobre 409 correos ya
asignados (2026-10-02): con k=3 el asunto correcto está entre los candidatos el 100 % de las
veces; el lote típico ve menos de la mitad del catálogo. 0 = catálogo entero (comportamiento
anterior).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0122_asuntos_candidates_k"
down_revision: str | None = "0121_inbox_fichas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE asuntos_settings ADD COLUMN candidates_k INTEGER NOT NULL DEFAULT 5 "
        "CHECK (candidates_k >= 0 AND candidates_k <= 50);"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE asuntos_settings DROP COLUMN IF EXISTS candidates_k;")
