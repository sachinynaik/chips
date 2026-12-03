"""add harvester status table

Revision ID: 017
Revises: 016_add_brief_hypotheses
Create Date: 2026-08-09
"""

from __future__ import annotations

from alembic import op


revision = "017"
down_revision = "016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS cortex_harvester_status (
            status_key           TEXT PRIMARY KEY
                                 CHECK (status_key = 'default'),
            last_started_at      TIMESTAMPTZ,
            last_finished_at     TIMESTAMPTZ,
            last_succeeded_at    TIMESTAMPTZ,
            last_failed_at       TIMESTAMPTZ,
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            last_error           TEXT,
            last_run_result      TEXT
                                 CHECK (last_run_result IN ('running', 'succeeded', 'failed') OR last_run_result IS NULL),
            poll_interval_seconds INTEGER,
            updated_at           TIMESTAMPTZ DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS cortex_harvester_status")
