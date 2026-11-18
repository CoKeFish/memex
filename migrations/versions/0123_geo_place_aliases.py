"""geo: alias de lugares (el dueño nombra sus sitios) + marca `coarse` (ciudad/país no es destino)

Revision ID: 0123_geo_place_aliases
Revises: 0122_asuntos_candidates_k
Create Date: 2026-10-14

Desplazamientos, capa «destino» (docs/desplazamientos.md). Dos problemas medidos sobre el
calendario real: los lugares internos («Edificio de Ingeniería», «Auditorio Principal») Maps no
los conoce, y «Lima» o «Bolivia» sí los conoce pero como ciudad/país — no es un sitio al que se
calcule un viaje.

- `geo_place_aliases` — textos con los que el dueño nombra un lugar del catálogo. Regla
  determinista en la consolidación: si el `location` contiene un alias (por palabra completa, sin
  acentos ni mayúsculas) → ese lugar, SIN llamar a Maps. `alias_norm` es la clave (UNIQUE por
  usuario); re-declarar un alias lo re-apunta (la última palabra del dueño gana). Las anclas y sus
  alias son datos personales: viven acá, nunca en el repo.
- `geo_places.coarse` — el proveedor devolvió un área administrativa (país, región, ciudad,
  localidad, código postal). Sigue siendo un lugar del catálogo (sirve para «dónde estuvo»), pero
  el plan del día no le calcula tramos.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0123_geo_place_aliases"
down_revision: str | None = "0122_asuntos_candidates_k"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE geo_places ADD COLUMN coarse BOOLEAN NOT NULL DEFAULT FALSE;")
    op.execute(
        """
        CREATE TABLE geo_place_aliases (
            id         BIGSERIAL PRIMARY KEY,
            user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            place_id   BIGINT NOT NULL REFERENCES geo_places(id) ON DELETE CASCADE,
            alias      TEXT NOT NULL,
            alias_norm TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (user_id, alias_norm)
        );
        CREATE INDEX geo_place_aliases_place ON geo_place_aliases (place_id);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS geo_place_aliases CASCADE;")
    op.execute("ALTER TABLE geo_places DROP COLUMN IF EXISTS coarse;")
