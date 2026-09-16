"""Persist lossless evidence bundles with compiled briefs.

Revision ID: 020
Revises: 019
Create Date: 2026-09-07
"""

from alembic import op


revision = "020"
down_revision = "019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE cortex_briefs
        ADD COLUMN IF NOT EXISTS evidence_bundle JSONB NULL
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE cortex_briefs
        DROP COLUMN IF EXISTS evidence_bundle
        """
    )
