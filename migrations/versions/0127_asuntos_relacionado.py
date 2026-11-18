"""asuntos: relación «relacionado» (sin jerarquía ni orden)

Revision ID: 0127_asuntos_relacionado
Revises: 0126_asuntos_subasuntos
Create Date: 2026-10-19

El dueño pidió poder decir que un proyecto «está relacionado» con una beca. Ninguno de los tipos
(`parte_de`, `requisito_de`, `continua`) dice «tiene que ver con» sin jerarquía ni secuencia. La
pone el dueño o el agente; el asignador no (relacionar por afinidad es justo lo que tiene
prohibido).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0127_asuntos_relacionado"
down_revision: str | None = "0126_asuntos_subasuntos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE mod_asuntos_relations DROP CONSTRAINT mod_asuntos_relations_relation_type_check"
    )
    op.execute(
        "ALTER TABLE mod_asuntos_relations ADD CONSTRAINT "
        "mod_asuntos_relations_relation_type_check CHECK "
        "(relation_type IN ('parte_de', 'requisito_de', 'continua', 'relacionado'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM mod_asuntos_relations WHERE relation_type = 'relacionado'")
    op.execute(
        "ALTER TABLE mod_asuntos_relations DROP CONSTRAINT mod_asuntos_relations_relation_type_check"
    )
    op.execute(
        "ALTER TABLE mod_asuntos_relations ADD CONSTRAINT "
        "mod_asuntos_relations_relation_type_check CHECK "
        "(relation_type IN ('parte_de', 'requisito_de', 'continua'))"
    )
