"""link deterministic rejected outcomes to durable hypotheses

Revision ID: 022
Revises: 021
Create Date: 2026-09-08
"""

from alembic import op
import sqlalchemy as sa


revision = "022"
down_revision = "021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cortex_brief_outcomes",
        sa.Column("rejected_hypothesis_id", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("cortex_brief_outcomes", "rejected_hypothesis_id")
