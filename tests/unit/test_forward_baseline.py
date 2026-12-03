from __future__ import annotations

from pathlib import Path
from subprocess import CalledProcessError, CompletedProcess

import pytest

from chips.evaluation.forward import ForwardTask
from chips.evaluation import forward_baseline
from chips.evaluation.forward_baseline import isolated_forward_baseline


def _task(base_revision: str = "a" * 40, task_id: str = "forward-baseline") -> ForwardTask:
    return ForwardTask(
        task_id=task_id,
        task_text="Add a deterministic forward baseline.",
        base_revision=base_revision,
        acceptance_contract_artifact_id="contract:forward-baseline",
        task_kind="feature",
        source_refs=("issue:forward-baseline",),
    )


def _result(command: list[str], stdout: str = "") -> CompletedProcess[str]:
    return CompletedProcess(command, 0, stdout=stdout, stderr="")


def test_default_git_runner_returns_nonzero_result_for_diagnostic_reporting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command = ["git", "worktree", "add"]
    observed: dict[str, object] = {}

    def run(*args: object, **kwargs: object) -> CompletedProcess[str]:
        observed.update(kwargs)
        return CompletedProcess(command, 128, stdout="", stderr="target already exists")

    monkeypatch.setattr(forward_baseline.subprocess, "run", run)

    result = forward_baseline._run_git(command)

    assert result.returncode == 128
    assert result.stderr == "target already exists"
    assert observed["check"] is False


def test_baseline_rejects_a_dirty_source_before_creating_a_worktree(tmp_path: Path) -> None:
    commands: list[list[str]] = []

    def run(command: list[str]) -> CompletedProcess[str]:
        commands.append(command)
        return _result(command, " M src/chips/compiler/builder.py\n")

    with pytest.raises(ValueError, match="clean Git source"):
        with isolated_forward_baseline(
            _task(),
            repository=tmp_path / "source",
            worktree_root=tmp_path / "snapshots",
            run_command=run,
        ):
            pass

    assert commands == [
        [
            "git",
            "-C",
            str((tmp_path / "source").resolve()),
            "status",
            "--porcelain=v1",
            "--untracked-files=all",
        ]
    ]


def test_baseline_uses_the_exact_immutable_task_revision_and_cleans_its_snapshot(
    tmp_path: Path,
) -> None:
    task = _task()
    repository = tmp_path / "source"
    snapshots = tmp_path / "snapshots"
    expected_worktree = snapshots / task.task_id
    commands: list[list[str]] = []

    def run(command: list[str]) -> CompletedProcess[str]:
        commands.append(command)
        if command[-3:] == ["status", "--porcelain=v1", "--untracked-files=all"]:
            return _result(command)
        if command[-2:] == ["rev-parse", "a" * 40 + "^{commit}"]:
            return _result(command, task.base_revision + "\n")
        return _result(command)

    with isolated_forward_baseline(
        task,
        repository=repository,
        worktree_root=snapshots,
        run_command=run,
    ) as baseline:
        assert baseline.repository == repository.resolve()
        assert baseline.base_revision == task.base_revision
        assert baseline.worktree == expected_worktree.resolve()

    assert commands == [
        [
            "git",
            "-C",
            str(repository.resolve()),
            "status",
            "--porcelain=v1",
            "--untracked-files=all",
        ],
        ["git", "-C", str(repository.resolve()), "rev-parse", task.base_revision + "^{commit}"],
        [
            "git",
            "-C",
            str(repository.resolve()),
            "worktree",
            "add",
            "--detach",
            str(expected_worktree.resolve()),
            task.base_revision,
        ],
        [
            "git",
            "-C",
            str(repository.resolve()),
            "worktree",
            "remove",
            "--force",
            str(expected_worktree.resolve()),
        ],
    ]


def test_baseline_rejects_a_symbolic_or_short_revision_even_when_git_resolves_it(tmp_path: Path) -> None:
    task = _task(base_revision="HEAD")

    def run(command: list[str]) -> CompletedProcess[str]:
        if command[-3:] == ["status", "--porcelain=v1", "--untracked-files=all"]:
            return _result(command)
        return _result(command, "a" * 40 + "\n")

    with pytest.raises(ValueError, match="full immutable commit SHA"):
        with isolated_forward_baseline(
            task,
            repository=tmp_path / "source",
            worktree_root=tmp_path / "snapshots",
            run_command=run,
        ):
            pass


def test_baseline_cleans_an_owned_snapshot_when_worktree_creation_fails_partway(tmp_path: Path) -> None:
    task = _task()
    repository = tmp_path / "source"
    snapshots = tmp_path / "snapshots"
    expected_worktree = (snapshots / task.task_id).resolve()
    commands: list[list[str]] = []

    def run(command: list[str]) -> CompletedProcess[str]:
        commands.append(command)
        if command[-3:] == ["status", "--porcelain=v1", "--untracked-files=all"]:
            return _result(command)
        if command[-2:] == ["rev-parse", task.base_revision + "^{commit}"]:
            return _result(command, task.base_revision + "\n")
        if command[3:5] == ["worktree", "add"]:
            raise CalledProcessError(1, command, stderr="partial worktree creation")
        return _result(command)

    with pytest.raises(CalledProcessError) as raised:
        with isolated_forward_baseline(
            task,
            repository=repository,
            worktree_root=snapshots,
            run_command=run,
        ):
            pass

    assert raised.value.stderr == "partial worktree creation"
    assert commands[-1] == [
        "git",
        "-C",
        str(repository.resolve()),
        "worktree",
        "remove",
        "--force",
        str(expected_worktree),
    ]


def test_baseline_reports_both_creation_and_cleanup_failures(tmp_path: Path) -> None:
    task = _task()

    def run(command: list[str]) -> CompletedProcess[str]:
        if command[-3:] == ["status", "--porcelain=v1", "--untracked-files=all"]:
            return _result(command)
        if command[-2:] == ["rev-parse", task.base_revision + "^{commit}"]:
            return _result(command, task.base_revision + "\n")
        if command[3:5] == ["worktree", "add"]:
            raise CalledProcessError(1, command, stderr="creation failed")
        return CompletedProcess(command, 1, stdout="", stderr="cleanup failed")

    with pytest.raises(ExceptionGroup) as raised:
        with isolated_forward_baseline(
            task,
            repository=tmp_path / "source",
            worktree_root=tmp_path / "snapshots",
            run_command=run,
        ):
            pass

    errors = raised.value.exceptions
    assert any(isinstance(error, CalledProcessError) for error in errors)
    assert any(isinstance(error, RuntimeError) for error in errors)


def test_baseline_rejects_a_task_id_that_escapes_the_snapshot_root(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="escapes the configured root"):
        with isolated_forward_baseline(
            _task(task_id="../escape"),
            repository=tmp_path / "source",
            worktree_root=tmp_path / "snapshots",
            run_command=lambda command: _result(command),
        ):
            pass
