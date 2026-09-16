"""Add the lossless persisted context brief snapshot.

Revision ID: 031
Revises: 030
"""

from __future__ import annotations

from alembic import op


revision = "031"
down_revision = "030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE cortex_briefs ADD COLUMN IF NOT EXISTS brief_snapshot JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE cortex_briefs DROP COLUMN IF EXISTS brief_snapshot")
