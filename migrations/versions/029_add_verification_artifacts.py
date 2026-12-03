"""Add append-only verification artifact storage.

Revision ID: 029
Revises: 028
"""

from alembic import op


revision = "029"
down_revision = "028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cortex_verification_artifacts (
            tenant_id TEXT NOT NULL CHECK (btrim(tenant_id) <> ''),
            artifact_id TEXT NOT NULL CHECK (btrim(artifact_id) <> ''),
            source_kind TEXT NOT NULL CHECK (btrim(source_kind) <> ''),
            payload JSONB NOT NULL,
            content_hash TEXT NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, artifact_id)
        )
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION chips_reject_verification_artifact_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'cortex_verification_artifacts are append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER cortex_verification_artifacts_append_only
        BEFORE UPDATE OR DELETE ON cortex_verification_artifacts
        FOR EACH ROW EXECUTE FUNCTION chips_reject_verification_artifact_mutation()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS cortex_verification_artifacts_append_only "
        "ON cortex_verification_artifacts"
    )
    op.execute("DROP FUNCTION IF EXISTS chips_reject_verification_artifact_mutation()")
    op.execute("DROP TABLE IF EXISTS cortex_verification_artifacts")
