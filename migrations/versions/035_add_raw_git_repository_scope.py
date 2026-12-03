"""Add repository identity to raw Git truth.

Revision ID: 035
Revises: 034
"""

from __future__ import annotations

from alembic import op


revision = "035"
down_revision = "034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Keep legacy rows unscoped; new scoped harvests supply their identity."""
    op.execute(
        "ALTER TABLE cortex_git_commits "
        "ADD COLUMN IF NOT EXISTS repository_id UUID NULL"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS cortex_git_commits_repository_tenant_sha "
        "ON cortex_git_commits (repository_id, tenant_id, sha)"
    )


def downgrade() -> None:
    op.execute(
        "DROP INDEX IF EXISTS cortex_git_commits_repository_tenant_sha"
    )
    op.execute(
        "ALTER TABLE cortex_git_commits "
        "DROP COLUMN IF EXISTS repository_id"
    )
