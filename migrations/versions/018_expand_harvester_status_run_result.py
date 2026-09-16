"""expand harvester status run result vocabulary

Revision ID: 018
Revises: 017
Create Date: 2026-08-09
"""

from __future__ import annotations

from alembic import op


revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE cortex_harvester_status
        DROP CONSTRAINT IF EXISTS cortex_harvester_status_last_run_result_check
        """
    )
    op.execute(
        """
        ALTER TABLE cortex_harvester_status
        ADD CONSTRAINT cortex_harvester_status_last_run_result_check
        CHECK (
            last_run_result IN (
                'running',
                'succeeded',
                'failed',
                'replaying',
                'blocked'
            )
            OR last_run_result IS NULL
        )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE cortex_harvester_status
        DROP CONSTRAINT IF EXISTS cortex_harvester_status_last_run_result_check
        """
    )
    op.execute(
        """
        ALTER TABLE cortex_harvester_status
        ADD CONSTRAINT cortex_harvester_status_last_run_result_check
        CHECK (
            last_run_result IN ('running', 'succeeded', 'failed')
            OR last_run_result IS NULL
        )
        """
    )
