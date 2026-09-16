"""add fenced lease fields to harvester status

Revision ID: 023
Revises: 022
Create Date: 2026-09-08
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "023"
down_revision = "022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cortex_harvester_status",
        sa.Column("active_run_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "cortex_harvester_status",
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("cortex_harvester_status", "last_heartbeat_at")
    op.drop_column("cortex_harvester_status", "active_run_id")
