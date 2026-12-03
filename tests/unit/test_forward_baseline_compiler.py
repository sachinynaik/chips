from __future__ import annotations

import json
import os
from pathlib import Path
import site
from subprocess import CalledProcessError, CompletedProcess
import sys
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest

from chips.compiler.brief_snapshot_repository import ForwardBriefSnapshot
from chips.compiler.models import ContextBrief, RetrievedItems
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_baseline_compiler import compile_forward_brief_in_baseline


def _task(*, source_paths: tuple[str, ...] = ()) -> ForwardTask:
    return ForwardTask(
        task_id="forward-baseline-compiler",
        task_text="Compile a brief using only the baseline checkout. " + " ".join(source_paths),
        base_revision="a" * 40,
        acceptance_contract_artifact_id="contract:forward-baseline-compiler",
        task_kind="feature",
        source_refs=("issue:forward-baseline-compiler",),
        source_paths=source_paths,
    )


def _brief(task: ForwardTask, brief_id) -> ContextBrief:
    from datetime import UTC, datetime

    return ContextBrief(
        brief_id=brief_id,
        task=task.task_text,
        scope=None,
        generated_at=datetime.now(UTC),
        latency_ms=1,
        task_kind=task.task_kind,
        retrieved=RetrievedItems(),
        ranked_signals=[],
        hard_constraints=[],
        compressed_context="baseline context",
    )


def test_compiler_uses_baseline_cwd_then_records_and_resolves_observed_provenance(
    tmp_path: Path,
) -> None:
    task = _task()
    brief_id = uuid4()
    brief = _brief(task, brief_id)
    commands: list[tuple[tuple[str, ...], Path, dict[str, Any], dict[str, str]]] = []
    repository = Mock()
    repository.has_snapshot_for_tenant.return_value = False
    repository.get_forward_for_tenant.return_value = ForwardBriefSnapshot(
        brief=brief, compiler_revision=task.base_revision
    )
    connection = Mock()

    timeouts: list[object] = []

    def run_process(command, **kwargs):
        commands.append((tuple(command), kwargs["cwd"], json.loads(kwargs["input"]), kwargs["env"]))
        timeouts.append(kwargs.get("timeout"))
        return CompletedProcess(command, 0, stdout=json.dumps({"brief_id": str(brief_id)}), stderr="")

    persisted = compile_forward_brief_in_baseline(
        task,
        worktree=tmp_path / "baseline",
        tenant_id="tenant-a",
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        database_url="postgresql://evidence/chips",
        environment={
            "CHIPS_DB_URL": "postgresql://wrong/chips",
            "PYTHONPATH": "preserve",
            "UNRELATED": "kept",
        },
        connection_factory=lambda: connection,
        repository_factory=lambda conn: repository,
        run_process=run_process,
        resolve_worktree_revision=lambda path: task.base_revision,
    )

    assert persisted.task is task
    assert persisted.brief is brief
    assert persisted.compiler_revision == task.base_revision
    assert timeouts == [15 * 60]  # E8: a hung embedding endpoint cannot hang the pilot
    assert commands[0][0][:2] == (sys.executable, "-c")
    assert commands[0][1] == tmp_path / "baseline"
    assert commands[0][2] == {"task": task.task_text, "scope": None, "files": None, "tenant_id": "tenant-a"}
    assert commands[0][3]["CHIPS_DB_URL"] == "postgresql://evidence/chips"
    assert commands[0][3]["CHIPS_REPOSITORY_ID"] == "81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa"
    assert commands[0][3]["CHIPS_TENANT_ID"] == "tenant-a"
    assert commands[0][3]["UNRELATED"] == "kept"
    assert commands[0][3]["PYTHONPATH"] == (
        f"{tmp_path / 'baseline' / 'src'}{os.pathsep}"
        f"{site.getusersitepackages()}{os.pathsep}preserve"
    )
    repository.record_forward_compiler_revision.assert_called_once_with(
        brief_id, "tenant-a", task.base_revision
    )
    repository.get_forward_for_tenant.assert_called_once_with(brief_id, "tenant-a")
    connection.close.assert_called_once()


def test_compiler_persists_revision_bound_task_source_paths(tmp_path: Path) -> None:
    task = _task(
        source_paths=(
            "src/chips/mcp/modules/feedback.py",
            "tests/mcp/modules/test_feedback_module.py",
        )
    )
    brief_id = uuid4()
    brief = _brief(task, brief_id)
    repository = Mock()
    repository.has_snapshot_for_tenant.return_value = False
    repository.get_forward_for_tenant.return_value = ForwardBriefSnapshot(
        brief=brief, compiler_revision=task.base_revision
    )
    connection = Mock()
    requests: list[dict[str, Any]] = []

    def run_process(command, **kwargs):
        requests.append(json.loads(kwargs["input"]))
        return CompletedProcess(command, 0, stdout=json.dumps({"brief_id": str(brief_id)}), stderr="")

    persisted = compile_forward_brief_in_baseline(
        task,
        worktree=tmp_path / "baseline",
        tenant_id=None,
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        database_url="postgresql://evidence/chips",
        environment={},
        connection_factory=lambda: connection,
        repository_factory=lambda conn: repository,
        run_process=run_process,
        resolve_worktree_revision=lambda path: task.base_revision,
    )

    assert requests == [
        {
            "task": task.task_text,
            "scope": None,
            "files": None,
            "tenant_id": None,
        }
    ]
    repository.record_derived_snapshot.assert_called_once()
    derived = repository.record_derived_snapshot.call_args.args[2]
    assert [item.path for item in derived.file_selection.items] == list(task.source_paths)
    assert all(
        item.source_commit_ids == (task.base_revision,)
        for item in derived.file_selection.items
    )
    assert persisted.brief_artifact_id == f"brief:{brief_id}"


def test_compiler_preserves_a_current_snapshot_instead_of_materializing_legacy_data(
    tmp_path: Path,
) -> None:
    task = _task()
    brief_id = uuid4()
    brief = _brief(task, brief_id)
    repository = Mock()
    repository.has_snapshot_for_tenant.return_value = True
    repository.get_forward_for_tenant.return_value = ForwardBriefSnapshot(
        brief=brief, compiler_revision=task.base_revision
    )
    connection = Mock()

    persisted = compile_forward_brief_in_baseline(
        task,
        worktree=tmp_path / "baseline",
        tenant_id=None,
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        database_url="postgresql://evidence/chips",
        environment={},
        connection_factory=lambda: connection,
        repository_factory=lambda conn: repository,
        run_process=lambda command, **kwargs: CompletedProcess(
            command,
            0,
            stdout=json.dumps(
                {"brief_id": str(brief_id), "legacy_snapshot": {"schema_version": 1}}
            ),
            stderr="",
        ),
        resolve_worktree_revision=lambda path: task.base_revision,
    )

    assert persisted.brief is brief
    repository.has_snapshot_for_tenant.assert_called_once_with(brief_id, None)
    repository.materialize_legacy_snapshot.assert_not_called()
    repository.record_forward_compiler_revision.assert_called_once_with(
        brief_id, None, task.base_revision
    )


def test_compiler_rejects_wrong_baseline_revision_before_subprocess_or_database(tmp_path: Path) -> None:
    task = _task()
    process_started = False

    def run_process(command, **kwargs):
        nonlocal process_started
        process_started = True
        raise AssertionError("must not start")

    with pytest.raises(ValueError, match="checked-out revision"):
        compile_forward_brief_in_baseline(
            task,
            worktree=tmp_path / "baseline",
            tenant_id="tenant-a",
            repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
            database_url="postgresql://evidence/chips",
            environment={},
            connection_factory=Mock(),
            repository_factory=Mock(),
            run_process=run_process,
            resolve_worktree_revision=lambda path: "different-sha",
        )

    assert process_started is False


def test_compiler_rejects_malformed_baseline_output_before_recording_provenance(tmp_path: Path) -> None:
    task = _task()
    repository = Mock()
    connection = Mock()

    with pytest.raises(ValueError, match="brief_id"):
        compile_forward_brief_in_baseline(
            task,
            worktree=tmp_path / "baseline",
            tenant_id="tenant-a",
            repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
            database_url="postgresql://evidence/chips",
            environment={},
            connection_factory=lambda: connection,
            repository_factory=lambda conn: repository,
            run_process=lambda command, **kwargs: CompletedProcess(
                command, 0, stdout=json.dumps({"brief_id": "not-a-uuid"}), stderr=""
            ),
            resolve_worktree_revision=lambda path: task.base_revision,
        )

    repository.record_forward_compiler_revision.assert_not_called()
    connection.close.assert_not_called()


def test_compiler_surfaces_baseline_child_stderr(tmp_path: Path) -> None:
    task = _task()

    def run_process(command, **kwargs):
        raise CalledProcessError(1, command, output="", stderr="baseline failure detail")

    with pytest.raises(RuntimeError, match="baseline failure detail"):
        compile_forward_brief_in_baseline(
            task,
            worktree=tmp_path / "baseline",
            tenant_id="tenant-a",
            repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
            database_url="postgresql://evidence/chips",
            environment={},
            connection_factory=Mock(),
            repository_factory=Mock(),
            run_process=run_process,
            resolve_worktree_revision=lambda path: task.base_revision,
        )
