from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, call
from uuid import UUID, uuid4

import pytest

from chips.compiler.models import ContextBrief, RankedSignal, RetrievedItems, SourceStatus
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_preparation import prepare_forward_persisted_brief


def _task(base_revision: str = "abc123") -> ForwardTask:
    return ForwardTask(
        task_id="forward-brief-preparation",
        task_text="prepare a persisted forward brief",
        base_revision=base_revision,
        acceptance_contract_artifact_id="contract:forward-brief-preparation",
        task_kind="feature",
        source_refs=("source:issue-1",),
    )


def _brief(
    task: ForwardTask,
    brief_id: UUID,
    *,
    task_text: str | None = None,
    tenant_id: str | None = None,
) -> ContextBrief:
    return ContextBrief(
        brief_id=brief_id,
        task=task.task_text if task_text is None else task_text,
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


def test_prepare_returns_exact_persisted_brief_from_single_build_call() -> None:
    task = _task()
    brief = _brief(task, uuid4(), tenant_id="tenant-a")
    builder = Mock()
    builder.build.return_value = brief
    snapshot_repository = Mock()

    persisted = prepare_forward_persisted_brief(
        task,
        builder,
        tenant_id="tenant-a",
        compiler_revision=task.base_revision,
        snapshot_repository=snapshot_repository,
    )

    assert persisted.task is task
    assert persisted.brief is brief
    assert persisted.base_revision == task.base_revision
    assert persisted.compiler_revision == task.base_revision
    snapshot_repository.record_forward_compiler_revision.assert_called_once_with(
        brief.brief_id, "tenant-a", task.base_revision
    )
    assert persisted.brief_artifact_id == f"brief:{brief.brief_id}"
    assert builder.mock_calls == [
        call.build(task.task_text, scope=None, files=None, tenant_id="tenant-a", repo_root=None)
    ]


def test_prepare_passes_anonymous_defaults_through_unchanged() -> None:
    task = _task()
    brief = _brief(task, uuid4(), tenant_id=None)
    builder = Mock()
    builder.build.return_value = brief
    snapshot_repository = Mock()

    persisted = prepare_forward_persisted_brief(
        task,
        builder,
        tenant_id=None,
        compiler_revision=task.base_revision,
        snapshot_repository=snapshot_repository,
    )

    assert persisted.brief is brief
    assert builder.mock_calls == [
        call.build(task.task_text, scope=None, files=None, tenant_id=None, repo_root=None)
    ]


def test_prepare_passes_non_default_inputs_through_unchanged() -> None:
    task = _task()
    brief = _brief(task, uuid4(), tenant_id="tenant-a")
    builder = Mock()
    builder.build.return_value = brief
    snapshot_repository = Mock()
    files = ["src/chips/evaluation/forward_preparation.py"]
    repo_root = Path("C:/workspace/chips")

    persisted = prepare_forward_persisted_brief(
        task,
        builder,
        tenant_id="tenant-a",
        compiler_revision=task.base_revision,
        snapshot_repository=snapshot_repository,
        scope="evaluation",
        files=files,
        repo_root=repo_root,
    )

    assert persisted.brief is brief
    assert builder.mock_calls == [
        call.build(
            task.task_text,
            scope="evaluation",
            files=files,
            tenant_id="tenant-a",
            repo_root=repo_root,
        )
    ]


def test_prepare_propagates_task_mismatch_without_repairing_brief() -> None:
    task = _task()
    builder = Mock()
    snapshot_repository = Mock()
    builder.build.return_value = _brief(
        task, uuid4(), task_text="different task", tenant_id="tenant-a"
    )

    with pytest.raises(ValueError, match="brief task_text must match the forward task"):
        prepare_forward_persisted_brief(
            task, builder, tenant_id="tenant-a", compiler_revision=task.base_revision
            , snapshot_repository=snapshot_repository
        )

    assert builder.mock_calls == [
        call.build(task.task_text, scope=None, files=None, tenant_id="tenant-a", repo_root=None)
    ]


@pytest.mark.parametrize(
    ("requested_tenant", "returned_tenant"),
    [("tenant-a", "tenant-b"), (None, "tenant-a")],
)
def test_prepare_rejects_builder_brief_with_mismatched_tenant_identity(
    requested_tenant: str | None, returned_tenant: str | None
) -> None:
    task = _task()
    builder = Mock()
    snapshot_repository = Mock()
    builder.build.return_value = _brief(task, uuid4(), tenant_id=returned_tenant)

    with pytest.raises(ValueError, match="brief tenant_id must match the requested tenant"):
        prepare_forward_persisted_brief(
            task,
            builder,
            tenant_id=requested_tenant,
            compiler_revision=task.base_revision,
            snapshot_repository=snapshot_repository,
        )

    assert builder.mock_calls == [
        call.build(
            task.task_text,
            scope=None,
            files=None,
            tenant_id=requested_tenant,
            repo_root=None,
        )
    ]
