from __future__ import annotations

import json
import os
from pathlib import Path
import site
from subprocess import CalledProcessError, CompletedProcess
import sys

import pytest

from chips.evaluation.environment import ReplayDatabaseTarget
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_baseline_harvester import provision_forward_evidence_in_baseline
from chips.evaluation.runtime import ReplayRuntimeConfig


def _task() -> ForwardTask:
    return ForwardTask(
        task_id="forward-baseline-harvester",
        task_text="Harvest only with frozen source code.",
        base_revision="a" * 40,
        acceptance_contract_artifact_id="contract:forward-baseline-harvester",
        task_kind="feature",
        source_refs=("issue:forward-baseline-harvester",),
    )


def test_harvester_migrates_fresh_target_then_runs_baseline_daemon_in_its_worktree(
    tmp_path: Path,
) -> None:
    task = _task()
    target = ReplayDatabaseTarget(
        url="postgresql://example/chips_replay_forward",
        database_name="chips_replay_forward",
        task_id=task.task_id,
    )
    events: list[str] = []
    process_calls: list[tuple[tuple[str, ...], Path, dict[str, object], dict[str, str]]] = []

    def run_process(command, **kwargs):
        process_calls.append((tuple(command), kwargs["cwd"], json.loads(kwargs["input"]), kwargs["env"]))
        events.append("process")
        return CompletedProcess(command, 0, stdout=json.dumps({"harvested_count": 7}), stderr="")

    result = provision_forward_evidence_in_baseline(
        task,
        worktree=tmp_path / "baseline",
        config=ReplayRuntimeConfig(database_url="postgresql://example/chips", backfill_limit=11),
        environment={"CHIPS_DB_URL": "ignored", "PYTHONPATH": "preserve"},
        daemon_kwargs={"poll_interval": 3, "embedding_environment": {"E5": "enabled"}},
        target_factory=lambda database_url, task_id: target,
        ensure_target=lambda created: events.append("create"),
        assert_fresh=lambda url: events.append("fresh"),
        migrate=lambda url: events.append("migrate"),
        run_process=run_process,
        resolve_worktree_revision=lambda path: task.base_revision,
    )

    assert result.task_id == task.task_id
    assert result.base_revision == task.base_revision
    assert result.target is target
    assert result.worktree == tmp_path / "baseline"
    assert result.harvested_count == 7
    assert events == ["create", "fresh", "migrate", "process"]
    command, cwd, request, environment = process_calls[0]
    assert command[:2] == (sys.executable, "-c")
    assert cwd == tmp_path / "baseline"
    assert environment["CHIPS_DB_URL"] == target.url
    assert environment["PYTHONPATH"] == (
        f"{tmp_path / 'baseline' / 'src'}{os.pathsep}"
        f"{site.getusersitepackages()}{os.pathsep}preserve"
    )
    assert request == {
        "database_url": target.url,
        "repo_path": str(tmp_path / "baseline"),
        "poll_interval": 3,
        "embedding_environment": {"E5": "enabled"},
        "backfill_limit": 11,
    }


def test_harvester_rejects_wrong_revision_before_database_lifecycle_or_subprocess(tmp_path: Path) -> None:
    task = _task()
    events: list[str] = []

    with pytest.raises(ValueError, match="checked-out revision"):
        provision_forward_evidence_in_baseline(
            task,
            worktree=tmp_path / "baseline",
            config=ReplayRuntimeConfig(database_url="postgresql://example/chips"),
            environment={},
            daemon_kwargs={},
            target_factory=lambda database_url, task_id: (_ for _ in ()).throw(AssertionError("must not create")),
            assert_fresh=lambda url: events.append("fresh"),
            migrate=lambda url: events.append("migrate"),
            run_process=lambda command, **kwargs: (_ for _ in ()).throw(AssertionError("must not run")),
            resolve_worktree_revision=lambda path: "different-sha",
        )

    assert events == []


def test_harvester_creates_target_before_checking_that_it_is_fresh(tmp_path: Path) -> None:
    task = _task()
    target = ReplayDatabaseTarget("postgresql://example/target", "target", task.task_id)
    events: list[str] = []

    provision_forward_evidence_in_baseline(
        task,
        worktree=tmp_path / "baseline",
        config=ReplayRuntimeConfig(database_url="postgresql://example/chips"),
        environment={},
        daemon_kwargs={},
        target_factory=lambda database_url, task_id: target,
        ensure_target=lambda created: events.append(f"create:{created.database_name}"),
        assert_fresh=lambda url: events.append(f"fresh:{url}"),
        migrate=lambda url: events.append(f"migrate:{url}"),
        run_process=lambda command, **kwargs: CompletedProcess(
            command,
            0,
            stdout=json.dumps({"harvested_count": 0}),
            stderr="",
        ),
        resolve_worktree_revision=lambda path: task.base_revision,
    )

    assert events == [
        "create:target",
        "fresh:postgresql://example/target",
        "migrate:postgresql://example/target",
    ]


@pytest.mark.parametrize("stdout", ["not-json", json.dumps({"harvested_count": -1}), json.dumps({})])
def test_harvester_rejects_invalid_baseline_daemon_output(tmp_path: Path, stdout: str) -> None:
    task = _task()
    target = ReplayDatabaseTarget("postgresql://example/target", "target", task.task_id)

    with pytest.raises(ValueError, match="harvested_count|valid JSON"):
        provision_forward_evidence_in_baseline(
            task,
            worktree=tmp_path / "baseline",
            config=ReplayRuntimeConfig(database_url="postgresql://example/chips"),
            environment={},
            daemon_kwargs={},
            target_factory=lambda database_url, task_id: target,
            ensure_target=lambda created: None,
            assert_fresh=lambda url: None,
            migrate=lambda url: None,
            run_process=lambda command, **kwargs: CompletedProcess(command, 0, stdout=stdout, stderr=""),
            resolve_worktree_revision=lambda path: task.base_revision,
        )


def test_harvester_surfaces_frozen_subprocess_stderr(tmp_path: Path) -> None:
    task = _task()
    target = ReplayDatabaseTarget("postgresql://example/target", "target", task.task_id)

    def run_process(command, **kwargs):
        raise CalledProcessError(
            1,
            command,
            output="",
            stderr="TypeError: build_daemon() missing required argument",
        )

    with pytest.raises(
        RuntimeError,
        match=r"baseline harvester subprocess failed \(exit 1\): TypeError: build_daemon",
    ):
        provision_forward_evidence_in_baseline(
            task,
            worktree=tmp_path / "baseline",
            config=ReplayRuntimeConfig(database_url="postgresql://example/chips"),
            environment={},
            daemon_kwargs={},
            target_factory=lambda database_url, task_id: target,
            ensure_target=lambda created: None,
            assert_fresh=lambda url: None,
            migrate=lambda url: None,
            run_process=run_process,
            resolve_worktree_revision=lambda path: task.base_revision,
        )
