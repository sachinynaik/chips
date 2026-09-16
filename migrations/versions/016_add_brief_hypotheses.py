"""Add persisted ranked hypotheses per brief.

Revision ID: 016
Revises: 015
Create Date: 2026-08-08
"""
from alembic import op

revision = "016"
down_revision = "015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS cortex_brief_hypotheses (
            brief_id UUID NOT NULL,
            tenant_id TEXT,
            hypothesis_id TEXT NOT NULL,
            payload JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (brief_id, hypothesis_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS cortex_brief_hypotheses_lookup "
        "ON cortex_brief_hypotheses (tenant_id, brief_id, created_at)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS cortex_brief_hypotheses_lookup")
    op.execute("DROP TABLE IF EXISTS cortex_brief_hypotheses")
