from __future__ import annotations

from uuid import UUID

import psycopg
from psycopg import sql

from chips.compiler.models import QueuedConstraintRetireSuggestion
from chips.tenant import build_tenant_scope

_SELECT_COLS = (
    "s.id, s.tenant_id, s.constraint_id, s.source_brief_outcome_id, s.source_brief_id, "
    "s.accepted_hypothesis_id, s.status, s.created_at, s.reviewed_at, "
    "c.kind, c.constraint_text, c.target, d.verifier_outcome"
)


class ConstraintRetireSuggestionRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def get(
        self,
        suggestion_id: UUID,
        *,
        tenant_id: str | None = None,
    ) -> QueuedConstraintRetireSuggestion | None:
        scoped = build_tenant_scope(
            ["s.id = %s"],
            [str(suggestion_id)],
            tenant_id,
            column="s.tenant_id",
        )
        conditions = [sql.SQL("s.id = %s")]
        if tenant_id is not None:
            conditions.append(sql.SQL("s.tenant_id = %s"))
        query = sql.SQL(
            """
            SELECT {}
            FROM cortex_constraint_retire_suggestions s
            LEFT JOIN cortex_constraints c
              ON c.id = s.constraint_id AND c.tenant_id IS NOT DISTINCT FROM s.tenant_id
            LEFT JOIN cortex_decision_log d ON d.brief_id = s.source_brief_id
            WHERE {}
            """
        ).format(sql.SQL(_SELECT_COLS), sql.SQL(" AND ").join(conditions))
        row = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchone()
        return self._row_to_suggestion(row) if row is not None else None

    def enqueue_many(
        self,
        *,
        source_brief_outcome_id: UUID,
        source_brief_id: UUID,
        constraint_ids: list[UUID],
        tenant_id: str | None = None,
        accepted_hypothesis_id: str | None = None,
    ) -> list[UUID]:
        ids: list[UUID] = []
        seen: set[UUID] = set()
        for constraint_id in constraint_ids:
            if constraint_id in seen:
                continue
            seen.add(constraint_id)
            ids.append(
                self._enqueue_one(
                    source_brief_outcome_id=source_brief_outcome_id,
                    source_brief_id=source_brief_id,
                    constraint_id=constraint_id,
                    tenant_id=tenant_id,
                    accepted_hypothesis_id=accepted_hypothesis_id,
                )
            )
        return ids

    def _enqueue_one(
        self,
        *,
        source_brief_outcome_id: UUID,
        source_brief_id: UUID,
        constraint_id: UUID,
        tenant_id: str | None = None,
        accepted_hypothesis_id: str | None = None,
    ) -> UUID:
        existing = self._conn.execute(
            """
            SELECT id
            FROM cortex_constraint_retire_suggestions
            WHERE source_brief_outcome_id = %s AND constraint_id = %s
            """,
            (str(source_brief_outcome_id), str(constraint_id)),
        ).fetchone()
        if existing is not None:
            return UUID(str(existing[0]))

        constraint = self._conn.execute(
            """
            SELECT id
            FROM cortex_constraints
            WHERE id = %s AND status = 'active' AND tenant_id IS NOT DISTINCT FROM %s
            """,
            (str(constraint_id), tenant_id),
        ).fetchone()
        if constraint is None:
            raise ValueError(f"active constraint not found: {constraint_id}")

        row = self._conn.execute(
            """
            INSERT INTO cortex_constraint_retire_suggestions (
                tenant_id, constraint_id, source_brief_outcome_id, source_brief_id,
                accepted_hypothesis_id
            )
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                tenant_id,
                str(constraint_id),
                str(source_brief_outcome_id),
                str(source_brief_id),
                accepted_hypothesis_id,
            ),
        ).fetchone()
        assert row is not None
        return UUID(str(row[0]))

    def list(
        self,
        *,
        status: str = "pending",
        tenant_id: str | None = None,
        verifier_status: str | None = None,
    ) -> list[QueuedConstraintRetireSuggestion]:
        conditions = ["s.status = %s"]
        params: list[object] = [status]
        if verifier_status is not None:
            conditions.append("d.verifier_outcome ->> 'status' = %s")
            params.append(verifier_status)
        scoped = build_tenant_scope(conditions, params, tenant_id, column="s.tenant_id")
        query_conditions = [sql.SQL("s.status = %s")]
        if verifier_status is not None:
            query_conditions.append(sql.SQL("d.verifier_outcome ->> 'status' = %s"))
        if tenant_id is not None:
            query_conditions.append(sql.SQL("s.tenant_id = %s"))
        query = sql.SQL(
            """
            SELECT {}
            FROM cortex_constraint_retire_suggestions s
            LEFT JOIN cortex_constraints c
              ON c.id = s.constraint_id AND c.tenant_id IS NOT DISTINCT FROM s.tenant_id
            LEFT JOIN cortex_decision_log d ON d.brief_id = s.source_brief_id
            WHERE {}
            ORDER BY s.created_at ASC, s.id ASC
            """
        ).format(sql.SQL(_SELECT_COLS), sql.SQL(" AND ").join(query_conditions))
        rows = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchall()
        return [self._row_to_suggestion(row) for row in rows]

    def review(
        self,
        suggestion_id: UUID,
        *,
        resolution: str,
        tenant_id: str | None = None,
    ) -> bool:
        if resolution not in {"retired", "dismissed"}:
            raise ValueError(f"unsupported retire suggestion resolution: {resolution}")
        if resolution == "retired":
            return self._retire_constraint_with_suggestion(
                suggestion_id,
                tenant_id=tenant_id,
            )
        scoped = build_tenant_scope(
            ["id = %s", "s.status = 'pending'"],
            [str(suggestion_id)],
            tenant_id,
            column="s.tenant_id",
        )
        conditions = [sql.SQL("id = %s"), sql.SQL("s.status = 'pending'")]
        if tenant_id is not None:
            conditions.append(sql.SQL("s.tenant_id = %s"))
        query = sql.SQL(
            """
            UPDATE cortex_constraint_retire_suggestions s
            SET status = %s, reviewed_at = now()
            WHERE {}
            RETURNING s.constraint_id
            """
        ).format(sql.SQL(" AND ").join(conditions))
        result = self._conn.execute(
            query,
            (resolution, *scoped.params),
        )
        row = result.fetchone()
        self._conn.commit()
        return row is not None

    def _retire_constraint_with_suggestion(
        self,
        suggestion_id: UUID,
        *,
        tenant_id: str | None,
    ) -> bool:
        """Atomically retire only the active constraint reviewed by this suggestion."""
        suggestion_scope = build_tenant_scope(
            ["s.id = %s", "s.status = 'pending'"],
            [str(suggestion_id)],
            tenant_id,
            column="s.tenant_id",
        )
        constraint_scope = build_tenant_scope(
            ["c.status = 'active'"],
            [],
            tenant_id,
            column="c.tenant_id",
        )
        suggestion_conditions = [sql.SQL("s.id = %s"), sql.SQL("s.status = 'pending'")]
        if tenant_id is not None:
            suggestion_conditions.append(sql.SQL("s.tenant_id = %s"))
        constraint_conditions = [sql.SQL("c.status = 'active'")]
        if tenant_id is not None:
            constraint_conditions.append(sql.SQL("c.tenant_id = %s"))
        query = sql.SQL(
            """
            WITH eligible_suggestion AS (
                SELECT s.constraint_id, s.tenant_id
                FROM cortex_constraint_retire_suggestions s
                WHERE {}
                FOR UPDATE
            ), retired_constraint AS (
                UPDATE cortex_constraints c
                SET status = 'superseded', updated_at = now()
                FROM eligible_suggestion eligible
                WHERE c.id = eligible.constraint_id
                  AND c.tenant_id IS NOT DISTINCT FROM eligible.tenant_id
                  AND {}
                RETURNING c.id
            )
            UPDATE cortex_constraint_retire_suggestions s
            SET status = 'retired', reviewed_at = now()
            FROM retired_constraint retired
            WHERE s.id = %s
              AND s.constraint_id = retired.id
              AND s.status = 'pending'
            RETURNING s.constraint_id
            """
        ).format(
            sql.SQL(" AND ").join(suggestion_conditions),
            sql.SQL(" AND ").join(constraint_conditions),
        )
        result = self._conn.execute(
            query,
            (
                *suggestion_scope.params,
                *constraint_scope.params,
                str(suggestion_id),
            ),
        )
        reviewed = result.fetchone() is not None
        self._conn.commit()
        return reviewed

    @staticmethod
    def _row_to_suggestion(r) -> QueuedConstraintRetireSuggestion:
        return QueuedConstraintRetireSuggestion(
            id=UUID(str(r[0])),
            tenant_id=str(r[1]) if r[1] else None,
            constraint_id=UUID(str(r[2])),
            source_brief_outcome_id=UUID(str(r[3])),
            source_brief_id=UUID(str(r[4])),
            accepted_hypothesis_id=str(r[5]) if r[5] else None,
            status=r[6],
            created_at=r[7],
            reviewed_at=r[8],
            constraint_kind=r[9],
            constraint_text=r[10],
            constraint_target=r[11] or {},
            source_verifier_outcome=r[12] or None,
        )
