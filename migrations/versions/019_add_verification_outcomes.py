"""Persist deterministic verifier outcomes and provenance.

Revision ID: 019
Revises: 018
Create Date: 2026-09-07
"""

from alembic import op


revision = "019"
down_revision = "018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE cortex_brief_outcomes
        ADD COLUMN IF NOT EXISTS verification_payload JSONB NULL
        """
    )
    op.execute(
        """
        ALTER TABLE cortex_brief_outcomes
        DROP CONSTRAINT IF EXISTS cortex_brief_outcomes_outcome_check
        """
    )
    op.execute(
        """
        ALTER TABLE cortex_brief_outcomes
        ADD CONSTRAINT cortex_brief_outcomes_outcome_check
        CHECK (
            outcome IN (
                'accepted', 'rejected', 'ignored', 'inconclusive',
                'verification_unavailable'
            )
        )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM cortex_brief_outcomes
                WHERE outcome IN ('inconclusive', 'verification_unavailable')
            ) THEN
                RAISE EXCEPTION
                    'cannot downgrade verification outcomes while newer outcome rows exist';
            END IF;
        END
        $$
        """
    )
    op.execute(
        """
        ALTER TABLE cortex_brief_outcomes
        DROP CONSTRAINT IF EXISTS cortex_brief_outcomes_outcome_check
        """
    )
    op.execute(
        """
        ALTER TABLE cortex_brief_outcomes
        ADD CONSTRAINT cortex_brief_outcomes_outcome_check
        CHECK (outcome IN ('accepted', 'rejected', 'ignored'))
        """
    )
    op.execute(
        """
        ALTER TABLE cortex_brief_outcomes
        DROP COLUMN IF EXISTS verification_payload
        """
    )
