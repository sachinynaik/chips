"""Preparation of fresh, persisted briefs for forward-pilot tasks."""

from __future__ import annotations

from pathlib import Path

from chips.compiler.brief_snapshot_repository import BriefSnapshotRepository
from chips.compiler.builder import BriefBuilder
from chips.evaluation.forward import ForwardTask, PersistedBrief


def prepare_forward_persisted_brief(
    task: ForwardTask,
    builder: BriefBuilder,
    *,
    tenant_id: str | None,
    compiler_revision: str,
    snapshot_repository: BriefSnapshotRepository,
    scope: str | None = None,
    files: list[str] | None = None,
    repo_root: Path | None = None,
) -> PersistedBrief:
    """Build once through the canonical writer and bind the resulting artifact."""
    brief = builder.build(
        task.task_text,
        scope=scope,
        files=files,
        tenant_id=tenant_id,
        repo_root=repo_root,
    )
    if brief.tenant_id != tenant_id:
        raise ValueError("brief tenant_id must match the requested tenant")
    snapshot_repository.record_forward_compiler_revision(
        brief.brief_id, tenant_id, compiler_revision
    )
    return PersistedBrief(
        task=task,
        brief=brief,
        base_revision=task.base_revision,
        brief_artifact_id=f"brief:{brief.brief_id}",
        compiler_revision=compiler_revision,
    )
