"""persist bounded harvester replay checkpoints

Revision ID: 024
Revises: 023
Create Date: 2026-09-08
"""

from __future__ import annotations

from alembic import op


revision = "024"
down_revision = "023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cortex_harvester_replay_checkpoints (
            run_id              UUID PRIMARY KEY,
            start_exclusive_sha TEXT NOT NULL,
            end_inclusive_sha   TEXT NOT NULL,
            max_commits         INTEGER NOT NULL CHECK (max_commits > 0),
            attempt_number      INTEGER NOT NULL CHECK (attempt_number > 0),
            status              TEXT NOT NULL
                                CHECK (status IN ('running', 'succeeded', 'failed')),
            failure_reason      TEXT,
            remediation         TEXT,
            started_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            finished_at         TIMESTAMPTZ,
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE cortex_harvester_replay_checkpoints")
