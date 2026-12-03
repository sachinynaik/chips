"""Persist compiler provenance for forward-pilot brief snapshots.

Revision ID: 036
Revises: 035
"""

from __future__ import annotations

from alembic import op


revision = "036"
down_revision = "035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE cortex_briefs ADD COLUMN IF NOT EXISTS forward_compiler_revision TEXT"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE cortex_briefs DROP COLUMN IF EXISTS forward_compiler_revision"
    )
