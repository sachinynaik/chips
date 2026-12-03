"""Read lossless, persisted evidence bundles by their owning brief."""

from __future__ import annotations

from uuid import UUID

import psycopg
from psycopg import sql

from chips.compiler.evidence_bundle_persistence import evidence_bundle_from_payload
from chips.compiler.models import EvidenceBundle
from chips.tenant import build_tenant_scope


class BriefEvidenceBundleRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def get_for_brief(
        self, brief_id: UUID, *, tenant_id: str | None = None
    ) -> EvidenceBundle | None:
        scoped = build_tenant_scope(["brief_id = %s"], [str(brief_id)], tenant_id)
        conditions = [sql.SQL("brief_id = %s")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        query = sql.SQL(
            "SELECT evidence_bundle FROM cortex_briefs WHERE {} LIMIT 1"
        ).format(sql.SQL(" AND ").join(conditions))
        row = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchone()
        if row is None or row[0] is None:
            return None
        if not isinstance(row[0], dict):
            raise ValueError("persisted evidence bundle must be an object")
        bundle = evidence_bundle_from_payload(row[0])
        if bundle.bundle_id != brief_id:
            raise ValueError("persisted evidence bundle identity does not match brief")
        return bundle
