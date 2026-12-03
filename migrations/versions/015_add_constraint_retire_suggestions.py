"""Add durable review queue for constraint retire suggestions.

Revision ID: 015
Revises: 014
Create Date: 2026-08-08
"""
from alembic import op

revision = "015"
down_revision = "014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS cortex_constraint_retire_suggestions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id TEXT,
            constraint_id UUID NOT NULL,
            source_brief_outcome_id UUID NOT NULL,
            source_brief_id UUID NOT NULL,
            accepted_hypothesis_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            reviewed_at TIMESTAMPTZ,
            CONSTRAINT cortex_constraint_retire_suggestions_status_chk
                CHECK (status IN ('pending', 'retired', 'dismissed'))
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS cortex_constraint_retire_suggestions_unique "
        "ON cortex_constraint_retire_suggestions (source_brief_outcome_id, constraint_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS cortex_constraint_retire_suggestions_lookup "
        "ON cortex_constraint_retire_suggestions (tenant_id, status, source_brief_id, created_at)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS cortex_constraint_retire_suggestions_lookup")
    op.execute("DROP INDEX IF EXISTS cortex_constraint_retire_suggestions_unique")
    op.execute("DROP TABLE IF EXISTS cortex_constraint_retire_suggestions")
