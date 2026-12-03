"""Add explicit provenance for memory embedding vectors.

Revision ID: 030
Revises: 029
"""

from alembic import op


revision = "030"
down_revision = "029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE cortex_memories
        ADD COLUMN IF NOT EXISTS embedding_space JSONB NULL
        CHECK (
            embedding_space IS NULL
            OR (
                jsonb_typeof(embedding_space) = 'object'
                AND embedding_space ?& ARRAY[
                    'provider', 'model', 'version', 'dimensions', 'metric',
                    'normalized', 'query_prefix', 'document_prefix'
                ]
                AND jsonb_typeof(embedding_space->'provider') = 'string'
                AND btrim(embedding_space->>'provider') <> ''
                AND jsonb_typeof(embedding_space->'model') = 'string'
                AND btrim(embedding_space->>'model') <> ''
                AND jsonb_typeof(embedding_space->'version') = 'string'
                AND btrim(embedding_space->>'version') <> ''
                AND (embedding_space->>'dimensions') ~ '^[1-9][0-9]*$'
                AND embedding_space->>'metric' = 'cosine'
                AND embedding_space->'normalized' = 'true'::jsonb
                AND jsonb_typeof(embedding_space->'query_prefix') = 'string'
                AND btrim(embedding_space->>'query_prefix') <> ''
                AND jsonb_typeof(embedding_space->'document_prefix') = 'string'
                AND btrim(embedding_space->>'document_prefix') <> ''
            )
        )
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE cortex_memories DROP COLUMN IF EXISTS embedding_space")
