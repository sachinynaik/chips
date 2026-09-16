"""add advisory brief reviews

Revision ID: 021
Revises: 020
Create Date: 2026-09-07
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cortex_brief_reviews",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("brief_id", sa.UUID(), sa.ForeignKey("cortex_briefs.brief_id"), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=True),
        sa.Column("reviewer", sa.Text(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("relevance", sa.SmallInteger(), nullable=False),
        sa.Column("completeness", sa.SmallInteger(), nullable=False),
        sa.Column("clarity", sa.SmallInteger(), nullable=False),
        sa.Column("constraint_safety", sa.SmallInteger(), nullable=False),
        sa.Column("cited_evidence_ids", postgresql.JSONB(), nullable=False),
        sa.Column("findings", postgresql.JSONB(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("verdict IN ('useful', 'needs_revision', 'unsafe')", name="cortex_brief_reviews_verdict_check"),
        sa.CheckConstraint("relevance BETWEEN 1 AND 5", name="cortex_brief_reviews_relevance_check"),
        sa.CheckConstraint("completeness BETWEEN 1 AND 5", name="cortex_brief_reviews_completeness_check"),
        sa.CheckConstraint("clarity BETWEEN 1 AND 5", name="cortex_brief_reviews_clarity_check"),
        sa.CheckConstraint("constraint_safety BETWEEN 1 AND 5", name="cortex_brief_reviews_constraint_safety_check"),
        sa.UniqueConstraint("brief_id", "idempotency_key", name="cortex_brief_reviews_idempotency_key"),
    )
    op.create_index("ix_cortex_brief_reviews_brief_id", "cortex_brief_reviews", ["brief_id"])


def downgrade() -> None:
    op.drop_index("ix_cortex_brief_reviews_brief_id", table_name="cortex_brief_reviews")
    op.drop_table("cortex_brief_reviews")
