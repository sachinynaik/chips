"""Persist source-linked human adjudications for shadow gate measurement.

Revision ID: 032
Revises: 031
"""

from alembic import op


revision = "032"
down_revision = "031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cortex_shadow_gate_reviews (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            decision_id UUID NOT NULL REFERENCES cortex_decision_log(id),
            tenant_id TEXT NOT NULL,
            reviewer TEXT NOT NULL,
            reference_outcome TEXT NOT NULL
                CHECK (reference_outcome IN ('good', 'bad')),
            evidence_artifact_ids JSONB NOT NULL,
            note TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE INDEX cortex_shadow_gate_reviews_decision_idx
        ON cortex_shadow_gate_reviews (tenant_id, decision_id, created_at)
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE cortex_shadow_gate_reviews")
