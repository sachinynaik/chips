"""Add outcome authority fields to cortex_brief_outcomes.

Revision ID: 014
Revises: 013
Create Date: 2026-08-08
"""
from alembic import op

revision = "014"
down_revision = "013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE cortex_brief_outcomes
        ADD COLUMN IF NOT EXISTS accepted_hypothesis_id TEXT NULL
        """
    )
    op.execute(
        """
        ALTER TABLE cortex_brief_outcomes
        ADD COLUMN IF NOT EXISTS resolved_constraint_ids JSONB
        DEFAULT '[]'::jsonb
        """
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE cortex_brief_outcomes DROP COLUMN IF EXISTS resolved_constraint_ids"
    )
    op.execute(
        "ALTER TABLE cortex_brief_outcomes DROP COLUMN IF EXISTS accepted_hypothesis_id"
    )
