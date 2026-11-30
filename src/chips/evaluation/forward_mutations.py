"""Fail-closed targeted mutation execution for forward-pilot evaluators."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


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
    run_process: MutationProcessRunner = subprocess.run,
) -> tuple[MutationResult, ...]:
    """Run each mutation in a private copy; unchanged source is never evaluated."""
    if not evaluator_command or any(not value for value in evaluator_command):
        raise ValueError("evaluator_command must be a non-empty argument vector")
    if not mutations:
        raise ValueError("at least one targeted mutation is required")
    if not worktree.is_dir():
        raise ValueError("mutation worktree must exist")

    results: list[MutationResult] = []
    for mutation in mutations:
        with TemporaryDirectory(prefix="chips_forward_mutation_") as temporary_directory:
            candidate = Path(temporary_directory) / "candidate"
            candidate_source = candidate / "src"
            shutil.copytree(worktree / "src", candidate_source, ignore=shutil.ignore_patterns(".pytest_cache"))
            _apply_exact_mutation(candidate / mutation.relative_path, mutation)
            completed = run_process(
                tuple(evaluator_command),
                cwd=candidate,
                capture_output=True,
                check=False,
                text=True,
            )
            results.append(
                MutationResult(
                    mutation_id=mutation.mutation_id,
                    killed=completed.returncode != 0,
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
