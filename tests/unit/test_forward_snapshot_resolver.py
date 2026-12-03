from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import Mock, call
from uuid import UUID, uuid4

import pytest

from chips.compiler.brief_snapshot_repository import (
    BriefSnapshotUnavailableError,
    ForwardBriefSnapshot,
)
from chips.compiler.models import ContextBrief, RankedSignal, RetrievedItems, SourceStatus
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_snapshot_resolver import make_snapshot_persisted_brief_resolver


def _task(base_revision: str = "abc123") -> ForwardTask:
    return ForwardTask(
        task_id="forward-snapshot-resolver",
        task_text="resolve persisted snapshot",
        base_revision=base_revision,
        acceptance_contract_artifact_id="contract:forward-snapshot-resolver",
        task_kind="feature",
        source_refs=("source:issue-1",),
    )


def _snapshot_for(
    task: ForwardTask, brief_id: UUID, tenant_id: str | None = "tenant-a"
) -> ContextBrief:
    return ContextBrief(
        brief_id=brief_id,
        task=task.task_text,
        scope="evaluation",
        generated_at=datetime(2026, 9, 12, tzinfo=timezone.utc),
        latency_ms=0,
        task_kind="feature",
        retrieved=RetrievedItems(
            memories=[], files=[], symbols=[], traces=[], tests=[], diffs=[]
        ),
        ranked_signals=[
            RankedSignal(
                item_id="memory-1",
                item_type="memory",
                score=0.9,
                signal_breakdown={"semantic": 0.9},
            )
        ],
        hard_constraints=[],
        compressed_context="persisted context",
        tenant_id=tenant_id,
        data_sources={
            "memory": SourceStatus(status="available", detail="ready", checked_at=None),
        },
        compression_trace={"kept": ["memory-1"]},
        forbidden_edits=[],
        allowed_edits=[],
        governor_decision={"triggered": False},
    )


def test_resolver_returns_snapshot_wrapper_bound_to_supplied_task_and_revision() -> None:
    brief_id = uuid4()
    artifact_id = f"brief:{brief_id}"
    task = _task()
    snapshot = _snapshot_for(task, brief_id)
    repository = Mock()
    repository.get_forward_for_tenant.return_value = ForwardBriefSnapshot(
        brief=snapshot, compiler_revision=task.base_revision
    )

    resolver = make_snapshot_persisted_brief_resolver(repository, tenant_id="tenant-a")
    persisted = resolver(task, artifact_id)

    assert persisted is not None
    assert persisted.task is task
    assert persisted.brief is snapshot
    assert persisted.base_revision == "abc123"
    assert persisted.compiler_revision == "abc123"
    assert persisted.brief_artifact_id == artifact_id
    assert repository.mock_calls == [call.get_forward_for_tenant(brief_id, "tenant-a")]


def test_resolver_passes_anonymous_tenant_identity_exactly() -> None:
    brief_id = uuid4()
    repository = Mock()
    task = _task()
    repository.get_forward_for_tenant.return_value = ForwardBriefSnapshot(
        brief=_snapshot_for(task, brief_id, tenant_id=None), compiler_revision=task.base_revision
    )

    persisted = make_snapshot_persisted_brief_resolver(repository, tenant_id=None)(task, f"brief:{brief_id}")

    assert persisted is not None
    assert repository.mock_calls == [call.get_forward_for_tenant(brief_id, None)]


@pytest.mark.parametrize(
    "artifact_id",
    ["memory:123", "brief:not-a-uuid", "brief:", "brief:00000000-0000-0000-0000-000000000000:extra"],
)
def test_resolver_rejects_malformed_or_wrong_artifact_without_repository_call(
    artifact_id: str,
) -> None:
    repository = Mock()

    persisted = make_snapshot_persisted_brief_resolver(repository, tenant_id="tenant-a")(_task(), artifact_id)

    assert persisted is None
    repository.assert_not_called()


def test_resolver_fails_closed_when_repository_reports_unavailable_snapshot() -> None:
    brief_id = uuid4()
    repository = Mock()
    repository.get_forward_for_tenant.side_effect = BriefSnapshotUnavailableError("unavailable")

    persisted = make_snapshot_persisted_brief_resolver(repository, tenant_id="tenant-a")(
        _task(), f"brief:{brief_id}"
    )

    assert persisted is None
    assert repository.mock_calls == [call.get_forward_for_tenant(brief_id, "tenant-a")]


def test_resolver_rejects_repository_identity_mismatch_via_unavailable_path() -> None:
    brief_id = uuid4()
    repository = Mock()
    repository.get_forward_for_tenant.side_effect = BriefSnapshotUnavailableError("mismatched brief identity")

    persisted = make_snapshot_persisted_brief_resolver(repository, tenant_id="tenant-a")(
        _task(), f"brief:{brief_id}"
    )

    assert persisted is None
    assert repository.mock_calls == [call.get_forward_for_tenant(brief_id, "tenant-a")]


def test_resolver_rejects_compiler_provenance_that_does_not_match_the_task() -> None:
    repository = Mock()
    task = _task()

    repository.get_forward_for_tenant.return_value = ForwardBriefSnapshot(
        brief=_snapshot_for(task, uuid4()), compiler_revision="other-revision"
    )

    persisted = make_snapshot_persisted_brief_resolver(repository, tenant_id="tenant-a")(
        task, f"brief:{uuid4()}"
    )

    assert persisted is None
    repository.assert_not_called()
