"""Immutable provenance links from a verified brief to external artifacts."""

from __future__ import annotations

from uuid import UUID

import psycopg


class BriefVerificationArtifactRepository:
    """Persist only artifact IDs already captured in the immutable registry."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def link(
        self,
        *,
        brief_id: UUID,
        tenant_id: str,
        artifact_ids: tuple[str, ...],
        commit: bool = True,
    ) -> None:
        for artifact_id in artifact_ids:
            self._conn.execute(
                """
                INSERT INTO cortex_brief_verification_artifacts (brief_id, tenant_id, artifact_id)
                VALUES (%s, %s, %s)
                ON CONFLICT (brief_id, tenant_id, artifact_id) DO NOTHING
                """,
                (str(brief_id), tenant_id, artifact_id),
            )
        if commit:
            self._conn.commit()
