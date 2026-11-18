"""Radar: el juez etiqueta el TIPO de cada correo (oferta/evento/otro) + descartes del radar.

Revision ID: 0117_radar
Revises: 0116_recordatorio_politicas

El dueño (2026-09-28): «necesito ver en algún espacio cosas que quizás me pueden interesar pero
que no están confirmadas: eventos que quizás me interesen o descuentos». Los anuncios con fecha ya
existen (calendario, `commitment='anuncio'`); las ofertas las descartaba el gate sin dejar rastro.
Ahora el juez, en la misma llamada, dice de qué TIPO es cada correo (`relevance_verdicts.tipo`), y
/radar lista los `oferta` que vienen de quien ya te escribe cosas relevantes. `radar_dismissed`
guarda lo que el dueño descartó del radar (no borra nada: el evento sigue en el calendario como
anuncio y el correo en el inbox).

Semilla del pasado: los veredictos ya emitidos no traen tipo; se marcan `oferta` los que el juez
razonó como descuento/promoción/publicidad (regex sobre `reason`), para que el radar no arranque
vacío. Los nuevos los etiqueta el juez.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0117_radar"
down_revision: str | None = "0116_recordatorio_politicas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE relevance_verdicts
            ADD COLUMN tipo TEXT NOT NULL DEFAULT 'otro'
            CHECK (tipo IN ('oferta', 'evento', 'otro'));
        UPDATE relevance_verdicts SET tipo = 'oferta'
        WHERE method = 'llm'
          AND reason ~* '(descuento|promoci|oferta|rebaja|publicidad|marketing|cup[oó]n|% ?off)';
        CREATE TABLE radar_dismissed (
            user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind       TEXT NOT NULL CHECK (kind IN ('anuncio', 'oferta')),
            item_id    BIGINT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, kind, item_id)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS radar_dismissed;
        ALTER TABLE relevance_verdicts DROP COLUMN IF EXISTS tipo;
        """
    )
