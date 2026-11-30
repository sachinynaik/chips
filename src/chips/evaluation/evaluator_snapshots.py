"""Evaluator-derived brief snapshots: append-only, file selection only (E2).

The compiled brief in ``cortex_briefs`` is never rewritten. An evaluator that
binds a brief to task-named source paths records a derived snapshot that may
differ from the original only in ``file_selection``; evaluation reads prefer
the derived row.
"""
from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from chips.compiler.brief_snapshot import context_brief_from_snapshot, context_brief_to_snapshot
from chips.compiler.brief_snapshot_repository import (
    BriefSnapshotRepository,
    BriefSnapshotUnavailableError,
    ForwardBriefSnapshot,
)
from chips.compiler.models import ContextBrief


def _without_selection(brief: ContextBrief) -> dict[str, Any]:
    snapshot = context_brief_to_snapshot(brief)
    snapshot.pop("file_selection", None)
    return snapshot


class EvaluatorSnapshotRepository(BriefSnapshotRepository):
    """Brief snapshots as the evaluator sees them: derived row if present, else original."""

    def record_derived_snapshot(
        self, brief_id: UUID, tenant_id: str | None, derived: ContextBrief,
    ) -> None:
        original = super().get_for_tenant(brief_id, tenant_id)
        if derived.brief_id != brief_id or _without_selection(derived) != _without_selection(original):
            raise ValueError("a derived evaluator snapshot may change only file_selection")
        payload = context_brief_to_snapshot(derived)
        inserted = self._connection.execute(
            "INSERT INTO cortex_evaluator_brief_snapshots (brief_id, tenant_id, snapshot) "
            "VALUES (%s, %s, %s::jsonb) ON CONFLICT (brief_id) DO NOTHING RETURNING brief_id",
            (str(brief_id), tenant_id, json.dumps(payload, sort_keys=True)),
        ).fetchone()
        if inserted is None:
            existing = self._derived(brief_id, tenant_id)
            if existing is None or context_brief_to_snapshot(existing) != payload:
                self._connection.rollback()
                raise ValueError("a different derived evaluator snapshot is already recorded")
        self._connection.commit()

    def _derived(self, brief_id: UUID, tenant_id: str | None) -> ContextBrief | None:
        if tenant_id is None:
            row = self._connection.execute(
                "SELECT snapshot FROM cortex_evaluator_brief_snapshots "
                "WHERE brief_id = %s AND tenant_id IS NULL",
                (str(brief_id),),
            ).fetchone()
        else:
            row = self._connection.execute(
                "SELECT snapshot FROM cortex_evaluator_brief_snapshots "
                "WHERE brief_id = %s AND tenant_id = %s",
                (str(brief_id), tenant_id),
            ).fetchone()
        if row is None:
            return None
        try:
            return context_brief_from_snapshot(row[0])
        except ValueError as exc:
            raise BriefSnapshotUnavailableError("derived evaluator snapshot is invalid") from exc

    def get_for_tenant(self, brief_id: UUID, tenant_id: str | None) -> ContextBrief:
        return self._derived(brief_id, tenant_id) or super().get_for_tenant(brief_id, tenant_id)

    def get_forward_for_tenant(self, brief_id: UUID, tenant_id: str | None) -> ForwardBriefSnapshot:
        original = super().get_forward_for_tenant(brief_id, tenant_id)
        derived = self._derived(brief_id, tenant_id)
        if derived is None:
            return original
        return ForwardBriefSnapshot(brief=derived, compiler_revision=original.compiler_revision)
