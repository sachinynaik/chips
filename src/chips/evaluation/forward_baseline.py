"""Clean, immutable Git baselines for forward-pilot evidence and arm execution."""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess

from chips.evaluation.forward import ForwardTask


GitRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]
_COMMIT_SHA = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True, slots=True)
class ForwardBaseline:
    """A detached worktree whose source and revision passed the pilot preflight."""

    task_id: str
    repository: Path
    base_revision: str
    worktree: Path

    def matches(self, task: ForwardTask) -> bool:
        """Return whether this snapshot is bound to exactly one forward task identity."""
        return self.task_id == task.task_id and self.base_revision == task.base_revision


def _run_git(command: list[str]) -> subprocess.CompletedProcess[str]:
    # Callers convert non-zero results into source-preserving diagnostics.
    # ``check=True`` would discard Git's stderr in a CalledProcessError first.
    return subprocess.run(command, check=False, capture_output=True, text=True)


@contextmanager
def isolated_forward_baseline(
    task: ForwardTask,
    *,
    repository: Path,
    worktree_root: Path,
    run_command: GitRunner = _run_git,
) -> Generator[ForwardBaseline, None, None]:
    """Yield one clean detached snapshot and remove it when the evaluation completes.

    The shared repository is never used directly for evidence or agent execution.  Its
    cleanliness and the task's exact commit identity are checked before `git worktree add`.
    """
    source = repository.resolve()
    snapshot_root = worktree_root.resolve()
    worktree = _worktree_path(snapshot_root, task.task_id)
    _require_full_commit_sha(task.base_revision)
    _assert_clean_source(source, run_command)
    _assert_resolves_to_task_revision(source, task.base_revision, run_command)

    snapshot_root.mkdir(parents=True, exist_ok=True)
    add_command = [
        "git",
        "-C",
        str(source),
        "worktree",
        "add",
        "--detach",
        str(worktree),
        task.base_revision,
    ]
    remove_command = ["git", "-C", str(source), "worktree", "remove", "--force", str(worktree)]
    try:
        _run_checked(add_command, run_command)
    except Exception as addition_error:
        try:
            _run_checked(remove_command, run_command)
        except Exception as cleanup_error:
            raise ExceptionGroup(
                "forward baseline creation and cleanup both failed",
                [addition_error, cleanup_error],
            ) from None
        raise
    except BaseException:
        try:
            _run_checked(remove_command, run_command)
        except Exception:
            pass
        raise

    try:
        yield ForwardBaseline(
            task_id=task.task_id,
            repository=source,
            base_revision=task.base_revision,
            worktree=worktree,
        )
    except Exception as action_error:
        try:
            _run_checked(remove_command, run_command)
        except Exception as cleanup_error:
            raise ExceptionGroup(
                "forward baseline action and cleanup both failed",
                [action_error, cleanup_error],
            ) from None
        raise
    except BaseException:
        try:
            _run_checked(remove_command, run_command)
        except Exception:
            pass
        raise
    else:
        _run_checked(remove_command, run_command)


def _worktree_path(root: Path, task_id: str) -> Path:
    candidate = (root / task_id).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise ValueError("forward baseline worktree path escapes the configured root") from error
    return candidate


def _require_full_commit_sha(revision: str) -> None:
    if _COMMIT_SHA.fullmatch(revision) is None:
        raise ValueError("forward task base_revision must be a full immutable commit SHA")


def _assert_clean_source(source: Path, run_command: GitRunner) -> None:
    result = _run_checked(
        [
            "git",
            "-C",
            str(source),
            "status",
            "--porcelain=v1",
            "--untracked-files=all",
        ],
        run_command,
    )
    if result.stdout.strip():
        raise ValueError("forward pilot requires a clean Git source repository")


def _assert_resolves_to_task_revision(source: Path, revision: str, run_command: GitRunner) -> None:
    result = _run_checked(
        ["git", "-C", str(source), "rev-parse", f"{revision}^{{commit}}"],
        run_command,
    )
    if result.stdout.strip() != revision:
        raise ValueError("forward task base_revision does not resolve to its exact immutable commit")


def _run_checked(command: list[str], run_command: GitRunner) -> subprocess.CompletedProcess[str]:
    result = run_command(command)
    if result.returncode != 0:
        detail = result.stderr.strip() or "unknown git failure"
        raise RuntimeError(f"forward baseline Git command failed: {detail}")
    return result
