from __future__ import annotations

import json
from uuid import UUID

import psycopg
from psycopg import sql

from chips.compiler.models import ConstraintCandidate, QueuedConstraintCandidate
from chips.tenant import build_tenant_scope

_SELECT_COLS = (
    "c.id, c.tenant_id, c.scope, c.claim, c.mechanism, c.cited_evidence, c.source_brief_id, "
    "c.source_hypothesis_id, c.source_brief_outcome_id, c.proposed_kind, c.proposed_target, c.status, "
    "c.promoted_constraint_id, c.created_at, c.reviewed_at, d.verifier_outcome"
)


class ConstraintCandidateRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def _assert_source_outcome_belongs_to_candidate(
        self, candidate: ConstraintCandidate
    ) -> None:
        if candidate.source_brief_outcome_id is None:
            return
        row = self._conn.execute(
            """
            SELECT brief_id, tenant_id
            FROM cortex_brief_outcomes
            WHERE id = %s
            """,
            (str(candidate.source_brief_outcome_id),),
        ).fetchone()
        if row is None:
            raise ValueError("candidate source outcome does not exist")
        outcome_tenant_id = str(row[1]) if row[1] else None
        if UUID(str(row[0])) != candidate.source_brief_id:
            raise ValueError("candidate source outcome must belong to its brief")
        if outcome_tenant_id != candidate.tenant_id:
            raise ValueError("candidate source outcome must match candidate tenant")

    def get(
        self,
        candidate_id: UUID,
        *,
        tenant_id: str | None = None,
    ) -> QueuedConstraintCandidate | None:
        scoped = build_tenant_scope(["c.id = %s"], [str(candidate_id)], tenant_id, column="c.tenant_id")
        conditions: list[sql.Composable] = [sql.SQL("c.id = %s")]
        if tenant_id is not None:
            conditions.append(sql.SQL("c.tenant_id = %s"))
        query = sql.SQL(
            """
            SELECT {columns}
            FROM cortex_constraint_candidates c
            LEFT JOIN cortex_decision_log d
              ON d.brief_id = c.source_brief_id
            WHERE {conditions}
            """
        ).format(
            columns=sql.SQL(_SELECT_COLS),
            conditions=sql.SQL(" AND ").join(conditions),
        )
        row = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchone()
        return self._row_to_candidate(row) if row else None

    def enqueue(self, candidate: ConstraintCandidate, *, commit: bool = True) -> UUID:
        self._assert_source_outcome_belongs_to_candidate(candidate)
        existing = self._conn.execute(
            """
            SELECT id, source_brief_outcome_id
            FROM cortex_constraint_candidates
            WHERE source_brief_id = %s AND source_hypothesis_id = %s
            """,
            (str(candidate.source_brief_id), candidate.source_hypothesis_id),
        ).fetchone()
        if existing is not None:
            existing_outcome_id = UUID(str(existing[1])) if existing[1] else None
            if (
                existing_outcome_id is not None
                and candidate.source_brief_outcome_id is not None
                and existing_outcome_id != candidate.source_brief_outcome_id
            ):
                raise ValueError("candidate source outcome conflicts with existing provenance")
            if existing_outcome_id is None and candidate.source_brief_outcome_id is not None:
                self._conn.execute(
                    """
                    UPDATE cortex_constraint_candidates
                    SET source_brief_outcome_id = %s
                    WHERE id = %s AND source_brief_outcome_id IS NULL
                    """,
                    (str(candidate.source_brief_outcome_id), str(existing[0])),
                )
                if commit:
                    self._conn.commit()
            return UUID(str(existing[0]))

        row = self._conn.execute(
            """
            INSERT INTO cortex_constraint_candidates (
                tenant_id, scope, claim, mechanism, cited_evidence,
                source_brief_id, source_hypothesis_id, source_brief_outcome_id,
                proposed_kind, proposed_target
            )
            VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s::jsonb)
            RETURNING id
            """,
            (
                candidate.tenant_id,
                candidate.scope,
                candidate.claim,
                candidate.mechanism,
                json.dumps(candidate.cited_evidence),
                str(candidate.source_brief_id),
                candidate.source_hypothesis_id,
                (
                    str(candidate.source_brief_outcome_id)
                    if candidate.source_brief_outcome_id
                    else None
                ),
                candidate.proposed_kind,
                json.dumps(candidate.proposed_target),
            ),
        ).fetchone()
        if commit:
            self._conn.commit()
        assert row is not None
        return UUID(str(row[0]))

    def list(
        self,
        *,
        scope: str | None = None,
        status: str = "pending",
        tenant_id: str | None = None,
        verifier_status: str | None = None,
    ) -> list[QueuedConstraintCandidate]:
        tenant_conditions = ["c.status = %s"]
        conditions: list[sql.Composable] = [sql.SQL("c.status = %s")]
        params: list[object] = [status]
        if scope is not None:
            tenant_conditions.append("c.scope = %s")
            conditions.append(sql.SQL("c.scope = %s"))
            params.append(scope)
        if verifier_status is not None:
            tenant_conditions.append("d.verifier_outcome ->> 'status' = %s")
            conditions.append(sql.SQL("d.verifier_outcome ->> 'status' = %s"))
            params.append(verifier_status)
        scoped = build_tenant_scope(tenant_conditions, params, tenant_id, column="c.tenant_id")
        if tenant_id is not None:
            conditions.append(sql.SQL("c.tenant_id = %s"))
        query = sql.SQL(
            """
            SELECT {columns}
            FROM cortex_constraint_candidates c
            LEFT JOIN cortex_decision_log d
              ON d.brief_id = c.source_brief_id
            WHERE {conditions}
            ORDER BY c.created_at ASC, c.id ASC
            """
        ).format(
            columns=sql.SQL(_SELECT_COLS),
            conditions=sql.SQL(" AND ").join(conditions),
        )
        rows = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchall()
        return [self._row_to_candidate(r) for r in rows]

    def review(
        self,
        candidate_id: UUID,
        *,
        resolution: str,
        promoted_constraint_id: UUID | None = None,
        tenant_id: str | None = None,
        commit: bool = True,
    ) -> bool:
        if resolution not in {"promoted", "dismissed"}:
            raise ValueError("candidate resolution must be promoted or dismissed")
        if resolution == "promoted" and promoted_constraint_id is None:
            raise ValueError("promoted candidate review requires promoted_constraint_id")
        if resolution == "dismissed" and promoted_constraint_id is not None:
            raise ValueError("dismissed candidate review must not include promoted_constraint_id")
        scoped = build_tenant_scope(["id = %s", "status = 'pending'"], [str(candidate_id)], tenant_id)
        conditions: list[sql.Composable] = [sql.SQL("id = %s"), sql.SQL("status = 'pending'")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        query = sql.SQL(
            """
            UPDATE cortex_constraint_candidates
            SET status = %s,
                promoted_constraint_id = %s,
                reviewed_at = now()
            WHERE {conditions}
              AND (
                  %s <> 'promoted'
                  OR EXISTS (
                      SELECT 1
                      FROM cortex_constraints promoted_constraint
                      WHERE promoted_constraint.id = %s
                        AND promoted_constraint.status = 'active'
                        AND promoted_constraint.tenant_id IS NOT DISTINCT FROM
                            cortex_constraint_candidates.tenant_id
                  )
              )
            """
        ).format(conditions=sql.SQL(" AND ").join(conditions))
        result = self._conn.execute(
            query,
            (
                resolution,
                str(promoted_constraint_id) if promoted_constraint_id else None,
                *scoped.params,
                resolution,
                str(promoted_constraint_id) if promoted_constraint_id else None,
            ),
        )
        if commit:
            self._conn.commit()
        return result.rowcount > 0

    @staticmethod
    def _row_to_candidate(r) -> QueuedConstraintCandidate:
        return QueuedConstraintCandidate(
            id=UUID(str(r[0])),
            tenant_id=str(r[1]) if r[1] else None,
            scope=r[2],
            claim=r[3],
            mechanism=r[4],
            cited_evidence=list(r[5] or []),
            source_brief_id=UUID(str(r[6])),
            source_hypothesis_id=r[7],
            source_brief_outcome_id=UUID(str(r[8])) if r[8] else None,
            proposed_kind=r[9],
            proposed_target=r[10] or {},
            status=r[11],
            promoted_constraint_id=UUID(str(r[12])) if r[12] else None,
            created_at=r[13],
            reviewed_at=r[14],
            source_verifier_outcome=r[15] or None,
        )
