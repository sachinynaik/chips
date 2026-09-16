"""Prevent duplicate human shadow-gate submissions from biasing metrics.

Revision ID: 033
Revises: 032
"""

from alembic import op


revision = "033"
down_revision = "032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM cortex_shadow_gate_reviews
                GROUP BY tenant_id, decision_id, reviewer
                HAVING COUNT(*) > 1
            ) THEN
                RAISE EXCEPTION
                    'cannot enforce shadow-review idempotency while duplicate reviewer submissions exist';
            END IF;
        END $$;
        """
    )
    op.create_unique_constraint(
        "cortex_shadow_gate_reviews_tenant_decision_reviewer_key",
        "cortex_shadow_gate_reviews",
        ["tenant_id", "decision_id", "reviewer"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "cortex_shadow_gate_reviews_tenant_decision_reviewer_key",
        "cortex_shadow_gate_reviews",
        type_="unique",
    )
