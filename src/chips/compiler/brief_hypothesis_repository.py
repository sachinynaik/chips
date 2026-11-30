from __future__ import annotations

import json
from uuid import UUID

import psycopg
from psycopg import sql

from chips.tenant import build_tenant_scope


class BriefHypothesisRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def replace_for_brief(
        self,
        *,
        brief_id: UUID,
        tenant_id: str | None,
        ranked_hypotheses: list[dict],
    ) -> None:
        # V5: the brief must belong to the caller's tenant (strict isolation).
        if tenant_id is None:
            owned = self._conn.execute(
                "SELECT 1 FROM cortex_briefs WHERE brief_id = %s AND tenant_id IS NULL",
                (str(brief_id),),
            ).fetchone()
        else:
            owned = self._conn.execute(
                "SELECT 1 FROM cortex_briefs WHERE brief_id = %s AND tenant_id = %s",
                (str(brief_id), tenant_id),
            ).fetchone()
        if owned is None:
            raise ValueError("brief not found for tenant")
        # A hypothesis an outcome already cites is evidence; never rewrite it.
        cited = self._conn.execute(
            """
            SELECT 1
            FROM cortex_brief_hypotheses h
            JOIN cortex_brief_outcomes o
              ON o.brief_id = h.brief_id
             AND h.hypothesis_id IN (o.accepted_hypothesis_id, o.rejected_hypothesis_id)
            WHERE h.brief_id = %s
            LIMIT 1
            """,
            (str(brief_id),),
        ).fetchone()
        if cited is not None:
            raise ValueError("hypotheses for this brief are already cited by an outcome")
        self._conn.execute(
            "DELETE FROM cortex_brief_hypotheses WHERE brief_id = %s AND tenant_id IS NOT DISTINCT FROM %s",
            (str(brief_id), tenant_id),
        )
        for hypothesis in ranked_hypotheses:
            self._conn.execute(
                """
                INSERT INTO cortex_brief_hypotheses (
                    brief_id, tenant_id, hypothesis_id, payload
                ) VALUES (%s, %s, %s, %s::jsonb)
                """,
                (
                    str(brief_id),
                    tenant_id,
                    hypothesis["hypothesis_id"],
                    json.dumps(hypothesis),
                ),
            )
        self._conn.commit()

    def exists(
        self,
        *,
        brief_id: UUID,
        hypothesis_id: str,
        tenant_id: str | None = None,
    ) -> bool:
        scoped = build_tenant_scope(
            ["brief_id = %s", "hypothesis_id = %s"],
            [str(brief_id), hypothesis_id],
            tenant_id,
        )
        conditions = [sql.SQL("brief_id = %s"), sql.SQL("hypothesis_id = %s")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        query = sql.SQL(
            "SELECT 1 FROM cortex_brief_hypotheses WHERE {} LIMIT 1"
        ).format(sql.SQL(" AND ").join(conditions))
        row = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchone()
        return row is not None

    def get(
        self,
        *,
        brief_id: UUID,
        hypothesis_id: str,
        tenant_id: str | None = None,
    ) -> dict | None:
        """Return the durable source payload for one scoped hypothesis."""
        scoped = build_tenant_scope(
            ["brief_id = %s", "hypothesis_id = %s"],
            [str(brief_id), hypothesis_id],
            tenant_id,
        )
        conditions = [sql.SQL("brief_id = %s"), sql.SQL("hypothesis_id = %s")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        query = sql.SQL(
            "SELECT payload FROM cortex_brief_hypotheses WHERE {} LIMIT 1"
        ).format(sql.SQL(" AND ").join(conditions))
        row = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchone()
        if row is None:
            return None
        if not isinstance(row[0], dict):
            raise ValueError("stored hypothesis payload must be an object")
        return row[0]
