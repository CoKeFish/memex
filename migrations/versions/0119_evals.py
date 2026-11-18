"""Vara de medir la calidad: casos reales con la respuesta correcta, y sus corridas

Revision ID: 0119_evals
Revises: 0118_finance_resoluciones

El dueño (2026-10-01): «quiero que el contenido tenga calidad: que lo que me diga, sugiera, lo que
considera relevante, realmente lo sea». La auditoría de ese día mostró que la calidad solo se
descubría leyendo a mano, y que cada regla nueva de un prompt se desplegaba sin saber si arreglaba
más de lo que rompía (una se tuvo que retirar el mismo día).

`eval_cases` guarda mensajes REALES del dueño con lo que el sistema debería sacar de ellos: los
casos son datos privados, por eso viven en la base y no en el repo (el código es público). Cada
caso apunta a una etapa (`extract` de un módulo, `gate`, `asuntos`), a los mensajes de la ventana
y a un `expect` en JSON que se verifica sin LLM (qué debe haber, qué no).

`eval_runs` / `eval_results` guardan cada corrida con la versión del código, para comparar antes y
después de un cambio de prompt o de regla.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0119_evals"
down_revision: str | None = "0118_finance_resoluciones"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE eval_cases (
            id          BIGSERIAL PRIMARY KEY,
            user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            -- Nombre corto y único: qué prueba el caso, en palabras del dueño.
            name        TEXT NOT NULL,
            -- extract (lo que saca un módulo) | gate (relevancia) | asuntos (a qué hilo va).
            stage       TEXT NOT NULL CHECK (stage IN ('extract', 'gate', 'asuntos')),
            -- Solo para `extract`: el módulo evaluado.
            module_slug TEXT,
            -- La ventana: los mensajes que el modelo ve juntos, como en producción.
            inbox_ids   BIGINT[] NOT NULL,
            -- Qué debe salir (ver `memex.evals.checks`).
            expect      JSONB NOT NULL,
            -- Por qué existe el caso: el error real del que nació.
            note        TEXT NOT NULL DEFAULT '',
            enabled     BOOLEAN NOT NULL DEFAULT TRUE,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (user_id, name),
            CHECK (cardinality(inbox_ids) > 0),
            CHECK ((stage = 'extract') = (module_slug IS NOT NULL))
        );

        CREATE TABLE eval_runs (
            id           BIGSERIAL PRIMARY KEY,
            user_id      BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            label        TEXT NOT NULL DEFAULT '',
            code_version TEXT NOT NULL DEFAULT '',
            started_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            finished_at  TIMESTAMPTZ,
            cases        INTEGER NOT NULL DEFAULT 0,
            passed       INTEGER NOT NULL DEFAULT 0,
            failed       INTEGER NOT NULL DEFAULT 0,
            errors       INTEGER NOT NULL DEFAULT 0,
            cost_usd     NUMERIC(12,6) NOT NULL DEFAULT 0
        );

        CREATE TABLE eval_results (
            run_id   BIGINT NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
            case_id  BIGINT NOT NULL REFERENCES eval_cases(id) ON DELETE CASCADE,
            -- pass | fail | error (la llamada falló: no dice nada de la calidad)
            outcome  TEXT NOT NULL CHECK (outcome IN ('pass', 'fail', 'error')),
            -- Por qué falló, en palabras; vacío si pasó.
            reasons  TEXT[] NOT NULL DEFAULT '{}',
            -- Lo que el sistema sacó (resumido), para leer el fallo sin volver a correr.
            produced JSONB NOT NULL DEFAULT '[]'::jsonb,
            cost_usd NUMERIC(12,6) NOT NULL DEFAULT 0,
            PRIMARY KEY (run_id, case_id)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS eval_results;
        DROP TABLE IF EXISTS eval_runs;
        DROP TABLE IF EXISTS eval_cases;
        """
    )
