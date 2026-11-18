"""geo: trazados de los recorridos del mapa (caché por par de lugares)

Revision ID: 0125_geo_route_shapes
Revises: 0124_transport_plan
Create Date: 2026-10-14

El dueño vio los recorridos de /mapa como líneas rectas entre paradas («no tiene sentido, salvo en
avión»). Un recorrido local se pinta ahora por calles: el trazado se pide UNA vez por par de lugares
(origen → destino) a un enrutador sin costo por llamada (OpenRouteService; perilla
`MEMEX_GEO_SHAPES_PROVIDER`) y queda acá para siempre. `polyline` NULL = el enrutador no encontró
ruta (se dibuja recta y no se vuelve a pedir). Los pares lejanos (≥ 150 km: vuelos, otra ciudad)
y los que tocan una ciudad/país no se enrutan: son una recta a propósito.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0125_geo_route_shapes"
down_revision: str | None = "0124_transport_plan"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE geo_route_shapes (
            id              BIGSERIAL PRIMARY KEY,
            user_id         BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            origin_place_id BIGINT NOT NULL REFERENCES geo_places(id) ON DELETE CASCADE,
            dest_place_id   BIGINT NOT NULL REFERENCES geo_places(id) ON DELETE CASCADE,
            provider        TEXT NOT NULL,
            polyline        TEXT,
            distance_m      INTEGER,
            duration_s      INTEGER,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (user_id, origin_place_id, dest_place_id)
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS geo_route_shapes CASCADE;")
