"""Adapter from forward-pilot artifacts to persisted lossless brief snapshots."""

from __future__ import annotations

from uuid import UUID

from chips.compiler.brief_snapshot_repository import (
    BriefSnapshotRepository,
    BriefSnapshotUnavailableError,
)
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_execution import PersistedBriefResolver


def make_snapshot_persisted_brief_resolver(
    repository: BriefSnapshotRepository, *, tenant_id: str | None
) -> PersistedBriefResolver:
    """Return a forward-pilot resolver backed exclusively by complete snapshots."""

    def resolve(task: ForwardTask, brief_artifact_id: str) -> PersistedBrief | None:
        prefix, separator, raw_brief_id = brief_artifact_id.partition(":")
        if (
            prefix != "brief"
            or separator != ":"
            or not raw_brief_id
            or ":" in raw_brief_id
        ):
            return None
        try:
            brief_id = UUID(raw_brief_id)
        except ValueError:
            return None
        if str(brief_id) != raw_brief_id:
            return None

        try:
            snapshot = repository.get_forward_for_tenant(brief_id, tenant_id)
        except BriefSnapshotUnavailableError:
            return None
        if snapshot.compiler_revision != task.base_revision:
            return None
        return PersistedBrief(
            task=task,
            brief=snapshot.brief,
            base_revision=task.base_revision,
            brief_artifact_id=brief_artifact_id,
            compiler_revision=snapshot.compiler_revision,
        )

    return resolve
