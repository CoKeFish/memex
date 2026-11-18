"""Finanzas: «ya lo pagué» sobre un cobro pendiente/fallido + nombre del producto en la suscripción

Revision ID: 0118_finance_resoluciones
Revises: 0117_radar

El dueño (2026-10-01): «el único cobro fallido es <proveedor>, es de estos días; de resto ya
pagué» y «<plan mensual de una app> ¿por qué no está en finanzas?; lo de la administración de
suscripciones no está funcionando del todo bien».

1. **Resolución de un cobro que no se movió.** Finanzas guardaba el aviso de «falló» o «pendiente»
   y nada lo cerraba salvo que llegara un recibo emparejable. `resolution` es la palabra del dueño
   sobre el pago CONSOLIDADO (la entidad que lee la página): `pagado` (lo pagó; cuenta como gasto
   si no hay otro registro de ese mismo pago) o `descartado` (no aplica: no era una deuda, o ya
   está registrado). `settled_by_id` apunta al pago real cuando existe, para no contarlo dos
   veces. La consolidación respeta la resolución al reescribir la fila (el `status` de un `pagado`
   sin `settled_by_id` queda `completada`).

2. **`product` en la suscripción**: el nombre con el que el dueño conoce lo que paga (el plan o la
   app), que no siempre es la razón social de quien cobra. Lo declara el recibo o lo escribe el
   dueño; el panel muestra el producto y, debajo, quién cobra.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0118_finance_resoluciones"
down_revision: str | None = "0117_radar"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE mod_finance_consolidated
            ADD COLUMN resolution TEXT
                CONSTRAINT mod_finance_consolidated_resolution_check
                CHECK (resolution IN ('pagado', 'descartado')),
            ADD COLUMN resolved_at TIMESTAMPTZ,
            ADD COLUMN settled_by_id BIGINT
                REFERENCES mod_finance_consolidated(id) ON DELETE SET NULL;
        CREATE INDEX mod_finance_consolidated_resolution
            ON mod_finance_consolidated (user_id)
            WHERE resolution IS NOT NULL;

        ALTER TABLE mod_finance_subscriptions
            ADD COLUMN product TEXT NOT NULL DEFAULT '';
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE mod_finance_subscriptions DROP COLUMN IF EXISTS product;
        DROP INDEX IF EXISTS mod_finance_consolidated_resolution;
        ALTER TABLE mod_finance_consolidated
            DROP COLUMN IF EXISTS settled_by_id,
            DROP COLUMN IF EXISTS resolved_at,
            DROP COLUMN IF EXISTS resolution;
        """
    )
