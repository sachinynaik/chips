"""Persist append-only verification lifecycle evidence.

Revision ID: 025
Revises: 024
Create Date: 2026-09-08
"""

from alembic import op


revision = "025"
down_revision = "024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cortex_verification_lifecycle_events (
            event_id UUID PRIMARY KEY,
            verification_id UUID NOT NULL,
            brief_id UUID NOT NULL,
            tenant_id TEXT NULL,
            event_index INTEGER NOT NULL CHECK (event_index > 0),
            state TEXT NOT NULL CHECK (
                state IN (
                    'submitted', 'verifying', 'accepted', 'rejected',
                    'inconclusive', 'verification_unavailable'
                )
            ),
            source_artifact_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            verification_payload JSONB NULL,
            outcome_id UUID NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (verification_id, event_index),
            CHECK (
                (state IN ('submitted', 'verifying')
                    AND verification_payload IS NULL
                    AND outcome_id IS NULL)
                OR
                (state IN (
                    'accepted', 'rejected', 'inconclusive',
                    'verification_unavailable'
                )
                    AND verification_payload IS NOT NULL
                    AND outcome_id IS NOT NULL)
            )
        )
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION chips_reject_verification_lifecycle_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'verification lifecycle events are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER cortex_verification_lifecycle_events_append_only
        BEFORE UPDATE OR DELETE ON cortex_verification_lifecycle_events
        FOR EACH ROW EXECUTE FUNCTION chips_reject_verification_lifecycle_mutation()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS cortex_verification_lifecycle_events_append_only "
        "ON cortex_verification_lifecycle_events"
    )
    op.execute("DROP TABLE IF EXISTS cortex_verification_lifecycle_events")
    op.execute("DROP FUNCTION IF EXISTS chips_reject_verification_lifecycle_mutation()")
