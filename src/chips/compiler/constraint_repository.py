"""Phase 0: ConstraintRepository — durable anti-regression / policy constraints.

The dynamic policy layer beside the static PolicyLoader. Add is idempotent
(SELECT-then-insert for friendly behavior) and race-safe (DB partial-unique index
on active rows; UniqueViolation falls back to the existing row). Retire is soft.
"""
from __future__ import annotations

import json
from uuid import UUID, uuid4

import psycopg
from psycopg import sql

from chips.compiler.constraints import dedup_hash
from chips.compiler.models import Constraint

_SELECT_COLS = (
    "id, tenant_id, scope_pattern, kind, constraint_text, reason, "
    "source_kind, source_ref, target, status, created_at"
)


class ConstraintRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def add(
        self,
        *,
        scope_pattern: str,
        kind: str,
        text: str,
        reason: str | None = None,
        source_kind: str | None = None,
        source_ref: str | None = None,
        target: dict | None = None,
        tenant_id: str | None = None,
        commit: bool = True,
    ) -> UUID:
        """Insert a constraint, idempotent on the dedup identity (active rows)."""
        constraint_id, _ = self.add_with_status(
            scope_pattern=scope_pattern,
            kind=kind,
            text=text,
            reason=reason,
            source_kind=source_kind,
            source_ref=source_ref,
            target=target,
            tenant_id=tenant_id,
            commit=commit,
        )
        return constraint_id

    def add_with_status(
        self,
        *,
        scope_pattern: str,
        kind: str,
        text: str,
        reason: str | None = None,
        source_kind: str | None = None,
        source_ref: str | None = None,
        target: dict | None = None,
        tenant_id: str | None = None,
        commit: bool = True,
    ) -> tuple[UUID, bool]:
        self._validate_provenance(
            reason=reason,
            source_kind=source_kind,
            source_ref=source_ref,
        )
        dh = dedup_hash(tenant_id, scope_pattern, kind, text, target)
        existing = self._find_active(dh)
        if existing is not None:
            return existing, False
        try:
            row = self._conn.execute(
                """
                INSERT INTO cortex_constraints
                    (tenant_id, scope_pattern, kind, constraint_text, reason,
                     source_kind, source_ref, target, dedup_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)
                RETURNING id
                """,
                (
                    tenant_id, scope_pattern, kind, text, reason,
                    source_kind, source_ref, json.dumps(target or {}), dh,
                ),
            ).fetchone()
            if commit:
                self._conn.commit()
            assert row is not None
            return UUID(str(row[0])), True
        except psycopg.errors.UniqueViolation:
            # Lost a race to a concurrent active insert — return the winner.
            self._conn.rollback()
            existing = self._find_active(dh)
            if existing is None:
                raise
            return existing, False

    @staticmethod
    def _validate_provenance(
        *,
        reason: str | None,
        source_kind: str | None,
        source_ref: str | None,
    ) -> None:
        """Reject dynamic constraints that cannot be audited or later reviewed."""
        for field, value in (
            ("reason", reason),
            ("source_kind", source_kind),
            ("source_ref", source_ref),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"constraint {field} is required")

    def retire(self, constraint_id: UUID, tenant_id: str | None = None) -> bool:
        """Soft-retire: status active → superseded (never hard-delete; audit trail)."""
        from chips.tenant import build_tenant_scope

        scoped = build_tenant_scope(["id = %s"], [str(constraint_id)], tenant_id)
        conditions = [sql.SQL("id = %s")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        query = sql.SQL(
            "UPDATE cortex_constraints SET status = 'superseded', updated_at = now() WHERE {}"
        ).format(sql.SQL(" AND ").join(conditions))
        self._conn.execute(
            query,
            tuple(scoped.params),
        )
        self._conn.commit()
        return True

    def supersede(
        self,
        *,
        superseded_constraint_id: UUID,
        replacement_constraint_id: UUID,
        tenant_id: str | None,
        source_ref: str,
    ) -> UUID:
        """Replace one active constraint while retaining immutable provenance."""

        if superseded_constraint_id == replacement_constraint_id:
            raise ValueError("a constraint cannot supersede itself")
        if not source_ref.strip():
            raise ValueError("supersession source_ref is required")

        rows = self._conn.execute(
            """
            SELECT id, tenant_id, status
            FROM cortex_constraints
            WHERE id IN (%s, %s)
            FOR UPDATE
            """,
            (superseded_constraint_id, replacement_constraint_id),
        ).fetchall()
        by_id = {UUID(str(row[0])): row for row in rows}
        predecessor = by_id.get(superseded_constraint_id)
        replacement = by_id.get(replacement_constraint_id)
        if predecessor is None or replacement is None:
            raise ValueError("supersession constraints must both exist")
        if predecessor[2] != "active":
            raise ValueError("supersession requires an active predecessor")
        if replacement[2] != "active":
            raise ValueError("supersession requires an active replacement")
        if any(
            (str(row[1]) if row[1] is not None else None) != tenant_id
            for row in (predecessor, replacement)
        ):
            raise ValueError("supersession constraints must match tenant_id")

        self._conn.execute(
            """
            UPDATE cortex_constraints
            SET status = 'superseded', updated_at = now()
            WHERE id = %s
            """,
            (superseded_constraint_id,),
        )
        supersession_id = uuid4()
        self._conn.execute(
            """
            INSERT INTO cortex_constraint_supersessions (
                id, superseded_constraint_id, replacement_constraint_id, tenant_id, source_ref
            ) VALUES (%s, %s, %s, %s, %s)
            """,
            (
                supersession_id,
                superseded_constraint_id,
                replacement_constraint_id,
                tenant_id,
                source_ref,
            ),
        )
        self._conn.commit()
        return supersession_id

    def for_scope(self, scope: str | None, tenant_id: str | None = None) -> list[Constraint]:
        """Active constraints for a scope: '*' (global) or exact match, mirroring
        PolicyLoader.for_scope; tenant-isolated; ordered recent-first.
        """
        from chips.tenant import build_tenant_scope

        scoped = build_tenant_scope(
            ["(scope_pattern = '*' OR scope_pattern = %s)", "status = 'active'"],
            [scope],
            tenant_id,
        )
        conditions = [
            sql.SQL("(scope_pattern = '*' OR scope_pattern = %s)"),
            sql.SQL("status = 'active'"),
        ]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        query = sql.SQL(
            "SELECT {} FROM cortex_constraints WHERE {} ORDER BY created_at DESC, id ASC"
        ).format(sql.SQL(_SELECT_COLS), sql.SQL(" AND ").join(conditions))
        rows = self._conn.execute(
            query,
            tuple(scoped.params),
        ).fetchall()
        return [self._row_to_constraint(r) for r in rows]

    def get_active(
        self,
        constraint_id: UUID,
        *,
        tenant_id: str | None = None,
        for_update: bool = False,
    ) -> Constraint | None:
        """Return one active constraint only when it belongs to the tenant scope."""
        from chips.tenant import build_tenant_scope

        scoped = build_tenant_scope(
            ["id = %s", "status = 'active'"], [str(constraint_id)], tenant_id
        )
        conditions = [sql.SQL("id = %s"), sql.SQL("status = 'active'")]
        if tenant_id is not None:
            conditions.append(sql.SQL("tenant_id = %s"))
        query = sql.SQL("SELECT {} FROM cortex_constraints WHERE {}{}").format(
            sql.SQL(_SELECT_COLS), sql.SQL(" AND ").join(conditions)
            , sql.SQL(" FOR UPDATE") if for_update else sql.SQL("")
        )
        row = self._conn.execute(query, tuple(scoped.params)).fetchone()
        return self._row_to_constraint(row) if row else None

    def _find_active(self, dedup: str) -> UUID | None:
        row = self._conn.execute(
            "SELECT id FROM cortex_constraints WHERE dedup_hash = %s AND status = 'active'",
            (dedup,),
        ).fetchone()
        return UUID(str(row[0])) if row else None

    @staticmethod
    def _row_to_constraint(r) -> Constraint:
        return Constraint(
            id=UUID(str(r[0])),
            tenant_id=str(r[1]) if r[1] else None,
            scope_pattern=r[2],
            kind=r[3],
            text=r[4],
            reason=r[5],
            source_kind=r[6],
            source_ref=r[7],
            target=r[8] or {},
            status=r[9],
            created_at=r[10],
        )
