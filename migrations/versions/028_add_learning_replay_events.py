"""Persist immutable inputs for accepted verifier-driven learning replay.

Revision ID: 028
Revises: 027
Create Date: 2026-09-08
"""

from alembic import op


revision = "028"
down_revision = "027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cortex_learning_replay_events (
            event_id UUID PRIMARY KEY,
            outcome_id UUID NOT NULL UNIQUE
                REFERENCES cortex_brief_outcomes(id) ON DELETE RESTRICT,
            brief_id UUID NOT NULL,
            tenant_id TEXT NULL,
            decision_id UUID NULL
                REFERENCES cortex_decision_log(id) ON DELETE RESTRICT,
            status TEXT NOT NULL CHECK (status IN ('ready', 'unavailable')),
            reason TEXT NULL,
            decision_policy_version TEXT NULL,
            learning_policy JSONB NOT NULL,
            reward_inputs JSONB NOT NULL,
            retrieved_memories JSONB NOT NULL DEFAULT '[]'::jsonb,
            ranked_signals JSONB NOT NULL DEFAULT '[]'::jsonb,
            hypothesis_payload JSONB NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CHECK (
                (status = 'ready'
                    AND decision_id IS NOT NULL
                    AND decision_policy_version IS NOT NULL
                    AND reason IS NULL)
                OR
                (status = 'unavailable'
                    AND decision_id IS NULL
                    AND decision_policy_version IS NULL
                    AND reason IS NOT NULL)
            )
        )
        """
    )
    op.execute(
        """
        CREATE INDEX cortex_learning_replay_events_brief_lookup
        ON cortex_learning_replay_events (tenant_id, brief_id, created_at)
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION chips_reject_learning_replay_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'learning replay events are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER cortex_learning_replay_events_append_only
        BEFORE UPDATE OR DELETE ON cortex_learning_replay_events
        FOR EACH ROW EXECUTE FUNCTION chips_reject_learning_replay_mutation()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS cortex_learning_replay_events_append_only "
        "ON cortex_learning_replay_events"
    )
    op.execute("DROP TABLE IF EXISTS cortex_learning_replay_events")
    op.execute("DROP FUNCTION IF EXISTS chips_reject_learning_replay_mutation()")
