"""asuntos: subasuntos (un solo padre por asunto)

Revision ID: 0126_asuntos_subasuntos
Revises: 0125_geo_route_shapes
Create Date: 2026-10-19

El dueño vio muchos asuntos sueltos que pertenecen a otro («lo de Lisboa debe ser un solo asunto»:
la beca, las estadías, la conferencia). La jerarquía ya cabía en `mod_asuntos_relations`
(`parte_de`: src es hijo de dst), pero nada impedía dos padres. Ahora (`requisito_de` sigue
libre: un examen puede ser requisito de dos cosas):
- a lo sumo UNA arista padre activa por asunto (índice único parcial);
- `status = 'replaced'`: la arista padre que se dejó al moverlo a otro padre (no es un rechazo:
  el agrupador puede volver a proponerla);
- tipo `viaje`: el paraguas típico (vuelos, estadías y el evento al que se va).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0126_asuntos_subasuntos"
down_revision: str | None = "0125_geo_route_shapes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS_OLD = "'evento','programa','hackathon','tramite','proyecto','comunidad','servicio','otro'"
_KINDS_NEW = _KINDS_OLD.replace("'otro'", "'viaje','otro'")


def upgrade() -> None:
    op.execute("ALTER TABLE mod_asuntos DROP CONSTRAINT mod_asuntos_kind_check")
    op.execute(
        "ALTER TABLE mod_asuntos ADD CONSTRAINT mod_asuntos_kind_check "
        f"CHECK (kind IN ({_KINDS_NEW}))"
    )
    op.execute(
        "ALTER TABLE mod_asuntos_relations DROP CONSTRAINT mod_asuntos_relations_status_check"
    )
    op.execute(
        "ALTER TABLE mod_asuntos_relations ADD CONSTRAINT mod_asuntos_relations_status_check "
        "CHECK (status IN ('active', 'rejected', 'replaced'))"
    )
    op.execute(
        "CREATE UNIQUE INDEX mod_asuntos_relations_one_parent ON mod_asuntos_relations "
        "(src_asunto_id) WHERE status = 'active' AND relation_type = 'parte_de'"
    )


def downgrade() -> None:
    op.execute("UPDATE mod_asuntos SET kind = 'otro' WHERE kind = 'viaje'")
    op.execute("ALTER TABLE mod_asuntos DROP CONSTRAINT mod_asuntos_kind_check")
    op.execute(
        "ALTER TABLE mod_asuntos ADD CONSTRAINT mod_asuntos_kind_check "
        f"CHECK (kind IN ({_KINDS_OLD}))"
    )
    op.execute("DROP INDEX IF EXISTS mod_asuntos_relations_one_parent")
    op.execute("UPDATE mod_asuntos_relations SET status = 'rejected' WHERE status = 'replaced'")
    op.execute(
        "ALTER TABLE mod_asuntos_relations DROP CONSTRAINT mod_asuntos_relations_status_check"
    )
    op.execute(
        "ALTER TABLE mod_asuntos_relations ADD CONSTRAINT mod_asuntos_relations_status_check "
        "CHECK (status IN ('active', 'rejected'))"
    )
