"""Link validated external verification artifacts to their source briefs.

Revision ID: 034
Revises: 033
"""

from alembic import op


revision = "034"
down_revision = "033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cortex_brief_verification_artifacts (
            brief_id UUID NOT NULL REFERENCES cortex_briefs(brief_id),
            tenant_id TEXT NOT NULL CHECK (btrim(tenant_id) <> ''),
            artifact_id TEXT NOT NULL CHECK (btrim(artifact_id) <> ''),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (brief_id, tenant_id, artifact_id),
            FOREIGN KEY (tenant_id, artifact_id)
                REFERENCES cortex_verification_artifacts(tenant_id, artifact_id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX cortex_brief_verification_artifacts_tenant_artifact_idx
        ON cortex_brief_verification_artifacts (tenant_id, artifact_id)
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE cortex_brief_verification_artifacts")
