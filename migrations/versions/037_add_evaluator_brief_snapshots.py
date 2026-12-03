"""Append-only evaluator-derived brief snapshots (E2).

The forward evaluator may bind a compiled brief to task-named source paths.
That derived snapshot is stored beside the original instead of overwriting
cortex_briefs.brief_snapshot, so the audit record stays what the compiler
produced.

Revision ID: 037
Revises: 036
Create Date: 2026-11-30
"""

from alembic import op


revision = "037"
down_revision = "036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cortex_evaluator_brief_snapshots (
            brief_id UUID PRIMARY KEY REFERENCES cortex_briefs (brief_id),
            tenant_id TEXT NULL,
            snapshot JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION chips_reject_evaluator_snapshot_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'evaluator brief snapshots are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER cortex_evaluator_brief_snapshots_append_only
        BEFORE UPDATE OR DELETE ON cortex_evaluator_brief_snapshots
        FOR EACH ROW EXECUTE FUNCTION chips_reject_evaluator_snapshot_mutation()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS cortex_evaluator_brief_snapshots_append_only "
        "ON cortex_evaluator_brief_snapshots"
    )
    op.execute("DROP TABLE IF EXISTS cortex_evaluator_brief_snapshots")
    op.execute("DROP FUNCTION IF EXISTS chips_reject_evaluator_snapshot_mutation()")
