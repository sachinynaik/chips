"""Fail-closed targeted mutation execution for forward-pilot evaluators."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from chips.process_tree import run_killing_tree


@dataclass(frozen=True, slots=True)
class TargetedMutation:
    mutation_id: str
    relative_path: str
    anchor: str
    replacement: str

    def __post_init__(self) -> None:
        if not all((self.mutation_id, self.relative_path, self.anchor, self.replacement)):
            raise ValueError("targeted mutation fields must be nonblank")
        path = Path(self.relative_path)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("targeted mutation path must be repository-relative")


@dataclass(frozen=True, slots=True)
class MutationResult:
    mutation_id: str
    killed: bool
    exit_code: int


MutationProcessRunner = Callable[..., subprocess.CompletedProcess[str]]

_PYTEST_FAILED = re.compile(r"\b\d+ failed\b")


class MutationControlFailed(RuntimeError):
    """The evaluator fails on unmutated source, so no mutant kill means anything."""


def _is_assertion_failure(completed: subprocess.CompletedProcess[str]) -> bool:
    """A kill is a failed property, not an import error or a missing variable (E4)."""
    if completed.returncode == 0:
        return False
    output = "\n".join((completed.stdout or "", completed.stderr or ""))
    return "AssertionError" in output or bool(_PYTEST_FAILED.search(output))


def _run_in_copy(
    worktree: Path,
    evaluator_command: Sequence[str],
    run_process: MutationProcessRunner,
    mutation: TargetedMutation | None,
) -> subprocess.CompletedProcess[str]:
    with TemporaryDirectory(prefix="chips_forward_mutation_") as temporary_directory:
        candidate = Path(temporary_directory) / "candidate"
        shutil.copytree(worktree / "src", candidate / "src", ignore=shutil.ignore_patterns(".pytest_cache"))
        if mutation is not None:
            _apply_exact_mutation(candidate / mutation.relative_path, mutation)
        return run_process(
            tuple(evaluator_command),
            cwd=candidate,
            capture_output=True,
            check=False,
            text=True,
        )


def file_signal_contract_mutations() -> tuple[TargetedMutation, ...]:
    """The four high-risk mutants frozen by the file-signal pilot contract."""
    return (
        TargetedMutation(
            "no-candidate-status",
            "src/chips/compiler/builder.py",
            'status="not_provided",\n                        detail="no caller-supplied files or inferred candidates",',
            'status="not_configured",\n                        detail="no caller-supplied files or inferred candidates",',
        ),
        TargetedMutation(
            "governor-file-signal-omission",
            "src/chips/compiler/builder.py",
            "file_signals = retrieve_file_signals(\n                self._conn, effective_files, tenant_id=tenant_id\n            )",
            "file_signals = []",
        ),
        TargetedMutation(
            "mcp-file-signals-omission",
            # The MCP brief now serves source status only through the agent
            # projection, so the omission mutant targets that projection.
            "src/chips/compiler/agent_brief.py",
            "for name, status in sorted(brief.data_sources.items())",
            "for name, status in sorted(brief.data_sources.items()) if name != 'file_signals'",
        ),
        TargetedMutation(
            "snapshot-unknown-status-coercion",
            "src/chips/compiler/brief_snapshot.py",
            "if status not in _SOURCE_STATUSES:",
            "if False:",
        ),
    )


def durability_contract_mutations() -> tuple[TargetedMutation, ...]:
    """High-risk durability-label mutants killed by the evaluator contract."""

    return (
        TargetedMutation(
            "durability-no-files-becomes-outcome",
            "src/chips/verifier/durability.py",
            "if not edited_files:",
            "if False:",
        ),
        TargetedMutation(
            "durability-window-boundary-inverted",
            "src/chips/verifier/durability.py",
            "brief_time <= event.occurred_at < window_end",
            "brief_time < event.occurred_at <= window_end",
        ),
        TargetedMutation(
            "durability-maturity-boundary-inverted",
            "src/chips/verifier/durability.py",
            "if now >= window_end:",
            "if now > window_end:",
        ),
    )


def run_targeted_mutations(
    worktree: Path,
    *,
    evaluator_command: Sequence[str],
    mutations: Sequence[TargetedMutation],
    run_process: MutationProcessRunner = run_killing_tree,
) -> tuple[MutationResult, ...]:
    """Run an unmutated control, then each mutation, each in a private copy."""
    if not evaluator_command or any(not value for value in evaluator_command):
        raise ValueError("evaluator_command must be a non-empty argument vector")
    if not mutations:
        raise ValueError("at least one targeted mutation is required")
    if not worktree.is_dir():
        raise ValueError("mutation worktree must exist")

    # A missing or ambiguous anchor is a configuration error: report it before
    # running anything.
    for mutation in mutations:
        target = worktree / mutation.relative_path
        if not target.is_file():
            raise ValueError(f"mutation target is missing: {mutation.relative_path}")
        count = target.read_text(encoding="utf-8").count(mutation.anchor)
        if count != 1:
            raise ValueError(f"mutation anchor must occur exactly once; found {count}")
    # E4: the same evaluator must pass on the unmutated copy first; otherwise an
    # environment or import failure would make every mutant look "killed".
    control = _run_in_copy(worktree, evaluator_command, run_process, None)
    if control.returncode != 0:
        raise MutationControlFailed(
            f"evaluator fails on the unmutated source (exit {control.returncode}); "
            "mutation results would be meaningless"
        )
    results: list[MutationResult] = []
    for mutation in mutations:
        completed = _run_in_copy(worktree, evaluator_command, run_process, mutation)
        results.append(
            MutationResult(
                mutation_id=mutation.mutation_id,
                killed=_is_assertion_failure(completed),
                exit_code=completed.returncode,
            )
        )
    return tuple(results)


def _apply_exact_mutation(path: Path, mutation: TargetedMutation) -> None:
    if not path.is_file():
        raise ValueError(f"mutation target is missing: {mutation.relative_path}")
    source = path.read_text(encoding="utf-8")
    count = source.count(mutation.anchor)
    if count != 1:
        raise ValueError(f"mutation anchor must occur exactly once; found {count}")
    path.write_text(source.replace(mutation.anchor, mutation.replacement, 1), encoding="utf-8")
