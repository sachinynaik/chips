"""Link deterministic constraint candidates to their source outcome.

Revision ID: 027
Revises: 026
Create Date: 2026-09-08
"""

from alembic import op


revision = "027"
down_revision = "026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE cortex_constraint_candidates
        ADD COLUMN IF NOT EXISTS source_brief_outcome_id UUID NULL
            REFERENCES cortex_brief_outcomes(id) ON DELETE RESTRICT
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS cortex_constraint_candidates_source_outcome_idx
        ON cortex_constraint_candidates (source_brief_outcome_id)
        WHERE source_brief_outcome_id IS NOT NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS cortex_constraint_candidates_source_outcome_idx")
    op.execute(
        "ALTER TABLE cortex_constraint_candidates "
        "DROP COLUMN IF EXISTS source_brief_outcome_id"
    )
