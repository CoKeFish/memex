"""transporte: plan del día (tramos entre compromisos) + caché de viajes

Revision ID: 0124_transport_plan
Revises: 0123_geo_place_aliases
Create Date: 2026-10-14

Desplazamientos S2 (docs/desplazamientos.md §3). El plan del día encadena los compromisos con
lugar del calendario (casa → clase → cita) y calcula un TRAMO por compromiso en dos modos (Uber
= carro con tráfico, transporte público). El dashboard, el resumen y el asistente LEEN estas
tablas; solo el planificador llama a Maps.

- `transport_trips` — caché de viajes por (origen, destino, modo, franja de media hora del día de
  semana): el mismo par a la misma hora no se vuelve a pedir dentro de la vigencia. Guarda el
  trazado (polyline codificada) para pintar la ruta real en /mapa.
- `transport_legs` — una fila por compromiso y fecha del plan (la última corrida gana): de dónde
  se asumió que sale la persona (casa / el compromiso anterior / sin origen), cuánto tarda en
  cada modo (`modes`, JSON), a qué hora salir (el modo más lento que llega) y si choca con el
  compromiso anterior (`status`).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0124_transport_plan"
down_revision: str | None = "0123_geo_place_aliases"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE transport_trips (
            id                BIGSERIAL PRIMARY KEY,
            user_id           BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            origin_place_id   BIGINT NOT NULL REFERENCES geo_places(id) ON DELETE CASCADE,
            dest_place_id     BIGINT NOT NULL REFERENCES geo_places(id) ON DELETE CASCADE,
            mode              TEXT NOT NULL,
            slot              SMALLINT NOT NULL,
            duration_s        INTEGER NOT NULL,
            static_duration_s INTEGER,
            distance_m        INTEGER,
            polyline          TEXT,
            summary           TEXT NOT NULL DEFAULT '',
            provider          TEXT NOT NULL,
            computed_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (user_id, origin_place_id, dest_place_id, mode, slot)
        );
        CREATE TABLE transport_legs (
            id               BIGSERIAL PRIMARY KEY,
            user_id          BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            event_id         BIGINT NOT NULL
                             REFERENCES mod_calendar_consolidated(id) ON DELETE CASCADE,
            plan_date        DATE NOT NULL,
            event_start      TIMESTAMPTZ NOT NULL,
            event_end        TIMESTAMPTZ,
            dest_place_id    BIGINT NOT NULL REFERENCES geo_places(id) ON DELETE CASCADE,
            origin_place_id  BIGINT REFERENCES geo_places(id) ON DELETE SET NULL,
            origin_kind      TEXT NOT NULL,
            origin_event_id  BIGINT,
            prev_end         TIMESTAMPTZ,
            kind             TEXT NOT NULL,
            status           TEXT NOT NULL,
            buffer_s         INTEGER NOT NULL,
            travel_s         INTEGER,
            leave_at         TIMESTAMPTZ,
            recommended_mode TEXT,
            modes            JSONB NOT NULL DEFAULT '{}'::jsonb,
            computed_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (user_id, event_id, plan_date)
        );
        CREATE INDEX transport_legs_day ON transport_legs (user_id, plan_date, event_start);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS transport_legs CASCADE;")
    op.execute("DROP TABLE IF EXISTS transport_trips CASCADE;")
