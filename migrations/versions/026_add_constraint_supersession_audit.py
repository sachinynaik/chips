"""Persist append-only constraint supersession provenance.

Revision ID: 026
Revises: 025
Create Date: 2026-09-08
"""

from alembic import op


revision = "026"
down_revision = "025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cortex_constraint_supersessions (
            id UUID PRIMARY KEY,
            superseded_constraint_id UUID NOT NULL,
            replacement_constraint_id UUID NOT NULL,
            tenant_id TEXT NULL,
            source_ref TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (superseded_constraint_id),
            CHECK (superseded_constraint_id <> replacement_constraint_id)
        )
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION chips_reject_constraint_supersession_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'constraint supersession audit is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER cortex_constraint_supersessions_append_only
        BEFORE UPDATE OR DELETE ON cortex_constraint_supersessions
        FOR EACH ROW EXECUTE FUNCTION chips_reject_constraint_supersession_mutation()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS cortex_constraint_supersessions_append_only "
        "ON cortex_constraint_supersessions"
    )
    op.execute("DROP TABLE IF EXISTS cortex_constraint_supersessions")
    op.execute("DROP FUNCTION IF EXISTS chips_reject_constraint_supersession_mutation()")
