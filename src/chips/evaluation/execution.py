"""Isolated pre-fix brief replay execution without accepted-change leakage."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeVar
from uuid import uuid4

from chips.compiler.builder import BriefBuilder
from chips.compiler.models import ContextBrief
from chips.compiler.verification import VerificationResult
from chips.evaluation.replay import (
    AgentRun,
    BriefEvaluation,
    HistoricalTask,
    RunComparison,
    compare_runs,
    evaluate_brief,
)
from chips.evaluation.runtime import PreFixEvidence


_TELEMETRY_FIELDS = (
    "tool_calls",
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "tool_errors",
    "repair_loops",
)


def _validate_telemetry(field_name: str, value: int | None) -> None:
    if value is None:
        return
    if type(value) is not int or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer or None")


@dataclass(frozen=True)
class CompilerInput:
    """The only historical-task fields a brief compiler may receive."""

    task_id: str
    task_text: str
    pre_fix_revision: str
    task_kind: str
    source_refs: tuple[str, ...]


@dataclass(frozen=True)
class BriefReplayRun:
    task_id: str
    worktree: Path
    evaluation: BriefEvaluation


@dataclass(frozen=True)
class ReplayBuilderBinding:
    """A builder explicitly attested to one task-scoped pre-fix evidence target."""

    builder: BriefBuilder
    evidence: PreFixEvidence


@dataclass(frozen=True)
class AgentInput:
    """The identical task input supplied to either arm of a paired agent run."""

    task_id: str
    task_text: str
    pre_fix_revision: str
    task_kind: str
    source_refs: tuple[str, ...]
    worktree: Path
    brief: ContextBrief | None


@dataclass(frozen=True)
class AgentExecution:
    """Observed execution facts reported by the agent harness, not its verdict."""

    tool_calls: int | None
    elapsed_seconds: float
    completed: bool
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    tool_errors: int | None = None
    repair_loops: int | None = None
    trace_artifact_id: str | None = None

    def __post_init__(self) -> None:
        if self.elapsed_seconds < 0:
            raise ValueError("elapsed_seconds must not be negative")
        for field_name in _TELEMETRY_FIELDS:
            _validate_telemetry(field_name, getattr(self, field_name))
        if self.trace_artifact_id is not None and not self.trace_artifact_id.strip():
            raise ValueError("trace_artifact_id must be nonblank when provided")


@dataclass(frozen=True)
class ExecutedTestEvidence:
    """One repository test path tied to a lossless verifier artifact."""

    test_path: str
    source_artifact_id: str

    def __post_init__(self) -> None:
        if (
            not self.test_path
            or "\\" in self.test_path
            or self.test_path.startswith("/")
            or self.test_path.startswith("../")
        ):
            raise ValueError("test_path must be repository-relative POSIX")
        if not self.source_artifact_id:
            raise ValueError("source_artifact_id is required")


@dataclass(frozen=True)
class VerificationEvidence:
    """Verifier-produced evidence for one isolated agent execution."""

    verification: VerificationResult
    executed_tests: tuple[ExecutedTestEvidence, ...] = ()

    def __post_init__(self) -> None:
        test_artifact_ids = {
            artifact_id
            for check in self.verification.checks
            if check.kind == "test"
            for artifact_id in check.source_artifact_ids
        }
        if any(
            evidence.source_artifact_id not in test_artifact_ids
            for evidence in self.executed_tests
        ):
            raise ValueError("executed test evidence must reference a test check artifact")
        paths = [evidence.test_path for evidence in self.executed_tests]
        if len(paths) != len(set(paths)):
            raise ValueError("executed test paths must be unique")


@dataclass(frozen=True)
class PairedReplayRun:
    task_id: str
    baseline: AgentRun
    chips: AgentRun
    comparison: RunComparison
    arm_order: tuple[Literal["baseline", "chips"], Literal["baseline", "chips"]] = (
        "baseline",
        "chips",
    )


@dataclass(frozen=True)
class CounterbalancedComparison:
    """Mean deltas across the two opposite execution orders for one task."""

    task_id: str
    file_recall_delta: float
    test_recall_delta: float
    tool_call_delta: float | None
    elapsed_seconds_delta: float
    verification_pass_delta: float
    completion_delta: float
    input_tokens_delta: float | None = None
    output_tokens_delta: float | None = None
    cached_tokens_delta: float | None = None
    tool_errors_delta: float | None = None
    repair_loops_delta: float | None = None


@dataclass(frozen=True)
class CounterbalancedReplayRun:
    """Causal replay evidence from two order-balanced, fresh-runner pairs."""

    task_id: str
    baseline_then_chips: PairedReplayRun
    chips_then_baseline: PairedReplayRun
    comparison: CounterbalancedComparison


@dataclass(frozen=True)
class ReplayArmRequest:
    """The immutable context a session factory receives for one replay arm."""

    task: HistoricalTask
    arm: ReplayArm
    worktree: Path
    evidence: PreFixEvidence


@dataclass(frozen=True)
class ReplayArmSession:
    """One externally isolated compiler, agent, verifier, and evidence-store session."""

    session_id: str
    evidence_store_id: str
    evidence: PreFixEvidence
    compiler: BriefCompiler
    agent: AgentRunner
    verifier: VerifierRunner
    close: Callable[[], None]

    def __post_init__(self) -> None:
        if not self.session_id or not self.evidence_store_id:
            raise ValueError("replay arm session requires session and evidence-store identities")


BriefCompiler = Callable[[CompilerInput, Path], ContextBrief]
AgentRunner = Callable[[AgentInput], AgentExecution]
VerifierRunner = Callable[[Path], VerificationEvidence]
ReplayBuilderFactory = Callable[[PreFixEvidence], ReplayBuilderBinding]
BriefCompilerFactory = Callable[[], BriefCompiler]
AgentRunnerFactory = Callable[[], AgentRunner]
VerifierRunnerFactory = Callable[[], VerifierRunner]
ReplayArmSessionFactory = Callable[[ReplayArmRequest], ReplayArmSession]
CommandRunner = Callable[[list[str]], None]
ChangedPathObserver = Callable[[Path, str], tuple[str, ...]]
WorktreeRevisionResolver = Callable[[Path], str]
WorktreeResult = TypeVar("WorktreeResult")
ReplayArm = Literal["baseline", "chips"]


def compile_with_builder(
    builder_factory: ReplayBuilderFactory,
    *,
    evidence: PreFixEvidence,
) -> BriefCompiler:
    """Construct a builder only from task-specific harvested pre-fix evidence."""
    if not callable(builder_factory):
        raise TypeError("replay compilation requires an evidence-bound builder factory")

    def compile_task(task_input: CompilerInput, worktree: Path) -> ContextBrief:
        if (
            task_input.task_id != evidence.task_id
            or task_input.pre_fix_revision != evidence.pre_fix_revision
        ):
            raise ValueError("replay compilation requires task-specific pre-fix evidence")
        binding = builder_factory(evidence)
        if not isinstance(binding, ReplayBuilderBinding) or binding.evidence != evidence:
            raise ValueError("replay builder factory returned an invalid evidence binding")
        return binding.builder.build(
            task_input.task_text,
            repo_root=worktree,
            allow_live_probes=False,
        )

    return compile_task


def _run_command(command: list[str]) -> None:
    subprocess.run(command, check=True)


def _worktree_revision(worktree: Path) -> str:
    completed = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    return completed.stdout.strip()


def _observe_changed_paths(worktree: Path, base_revision: str) -> tuple[str, ...]:
    """Read every agent-created repository path before verifier execution.

    E7: diff the working tree against the task's base revision, not HEAD, so
    edits the agent committed are still counted.
    """
    commands = (
        ("diff", base_revision, "--name-only", "--no-renames", "-z", "--"),
        ("ls-files", "--others", "--exclude-standard", "-z"),
    )
    paths: set[str] = set()
    for command in commands:
        completed = subprocess.run(
            ["git", "-C", str(worktree), *command],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        paths.update(
            path.replace("\\", "/")
            for path in completed.stdout.split("\0")
            if path
        )
    return tuple(sorted(paths))


def _worktree_path(root: Path, task: HistoricalTask) -> Path:
    safe_task_id = re.sub(r"[^A-Za-z0-9._-]+", "-", task.task_id).strip("-") or "task"
    resolved_root = root.resolve()
    path = (resolved_root / f"{safe_task_id}-{uuid4().hex}").resolve()
    if resolved_root not in path.parents:
        raise RuntimeError("replay worktree path escaped the configured root")
    return path


def _compiler_input(task: HistoricalTask) -> CompilerInput:
    return CompilerInput(
        task_id=task.task_id,
        task_text=task.task_text,
        pre_fix_revision=task.pre_fix_revision,
        task_kind=task.task_kind,
        source_refs=task.source_refs,
    )


def _agent_input(task: HistoricalTask, worktree: Path, brief: ContextBrief | None) -> AgentInput:
    compiler_input = _compiler_input(task)
    return AgentInput(
        task_id=compiler_input.task_id,
        task_text=compiler_input.task_text,
        pre_fix_revision=compiler_input.pre_fix_revision,
        task_kind=compiler_input.task_kind,
        source_refs=compiler_input.source_refs,
        worktree=worktree,
        brief=brief,
    )


def _run_in_worktree(
    task: HistoricalTask,
    *,
    repository: Path,
    worktree_root: Path,
    run_command: CommandRunner,
    action: Callable[[Path], WorktreeResult],
) -> tuple[Path, WorktreeResult]:
    worktree_root.mkdir(parents=True, exist_ok=True)
    worktree = _worktree_path(worktree_root, task)
    run_command(
        [
            "git",
            "-C",
            str(repository.resolve()),
            "worktree",
            "add",
            "--detach",
            str(worktree),
            task.pre_fix_revision,
        ]
    )
    try:
        return worktree, action(worktree)
    finally:
        run_command(
            [
                "git",
                "-C",
                str(repository.resolve()),
                "worktree",
                "remove",
                "--force",
                str(worktree),
            ]
        )


def _recall(expected: tuple[str, ...], observed: tuple[str, ...]) -> float:
    if not expected:
        return 1.0
    return round(len(set(expected).intersection(observed)) / len(expected), 4)


def run_brief_replay(
    task: HistoricalTask,
    *,
    repository: Path,
    worktree_root: Path,
    compiler: BriefCompiler,
    run_command: CommandRunner = _run_command,
) -> BriefReplayRun:
    """Compile a brief against an isolated pre-fix checkout and score it afterward."""
    worktree, brief = _run_in_worktree(
        task,
        repository=repository,
        worktree_root=worktree_root,
        run_command=run_command,
        action=lambda active_worktree: compiler(_compiler_input(task), active_worktree),
    )
    if not isinstance(brief, ContextBrief):
        raise RuntimeError("brief compiler did not return a ContextBrief")
    return BriefReplayRun(
        task_id=task.task_id,
        worktree=worktree,
        evaluation=evaluate_brief(task, brief),
    )


def _run_replay_arm(
    task: HistoricalTask,
    *,
    arm: ReplayArm,
    repository: Path,
    worktree_root: Path,
    compiler: BriefCompiler,
    agent: AgentRunner,
    verifier: VerifierRunner,
    run_command: CommandRunner,
    observe_changed_paths: ChangedPathObserver,
) -> AgentRun:
    def action(worktree: Path) -> tuple[AgentExecution, VerificationEvidence, tuple[str, ...]]:
        brief = compiler(_compiler_input(task), worktree) if arm == "chips" else None
        execution = agent(_agent_input(task, worktree, brief))
        changed_paths = observe_changed_paths(worktree, task.pre_fix_revision)
        return execution, verifier(worktree), changed_paths

    _, result = _run_in_worktree(
        task,
        repository=repository,
        worktree_root=worktree_root,
        run_command=run_command,
        action=action,
    )
    execution, evidence, changed_paths = result
    if not isinstance(execution, AgentExecution):
        raise RuntimeError(f"{arm} agent did not return an AgentExecution")
    if not isinstance(evidence, VerificationEvidence):
        raise RuntimeError(f"{arm} verifier did not return VerificationEvidence")
    return AgentRun(
        task_id=task.task_id,
        arm=arm,
        file_recall=_recall(task.expected_paths, changed_paths),
        test_recall=_recall(
            task.relevant_tests,
            tuple(item.test_path for item in evidence.executed_tests),
        ),
        tool_calls=execution.tool_calls,
        elapsed_seconds=execution.elapsed_seconds,
        verification_passed=evidence.verification.outcome == "accepted",
        completed=execution.completed,
        input_tokens=execution.input_tokens,
        output_tokens=execution.output_tokens,
        cached_tokens=execution.cached_tokens,
        tool_errors=execution.tool_errors,
        repair_loops=execution.repair_loops,
    )


def _paired_run(
    task: HistoricalTask,
    *,
    baseline: AgentRun,
    chips: AgentRun,
    arm_order: tuple[ReplayArm, ReplayArm],
) -> PairedReplayRun:
    return PairedReplayRun(
        task_id=task.task_id,
        baseline=baseline,
        chips=chips,
        comparison=compare_runs(baseline, chips),
        arm_order=arm_order,
    )


def run_paired_replay(
    task: HistoricalTask,
    *,
    repository: Path,
    worktree_root: Path,
    compiler: BriefCompiler,
    agent: AgentRunner,
    verifier: VerifierRunner,
    run_command: CommandRunner = _run_command,
    observe_changed_paths: ChangedPathObserver = _observe_changed_paths,
) -> PairedReplayRun:
    """Run one diagnostic baseline-then-CHIPS pair in independent worktrees."""
    baseline = _run_replay_arm(
        task,
        arm="baseline",
        repository=repository,
        worktree_root=worktree_root,
        compiler=compiler,
        agent=agent,
        verifier=verifier,
        run_command=run_command,
        observe_changed_paths=observe_changed_paths,
    )
    chips = _run_replay_arm(
        task,
        arm="chips",
        repository=repository,
        worktree_root=worktree_root,
        compiler=compiler,
        agent=agent,
        verifier=verifier,
        run_command=run_command,
        observe_changed_paths=observe_changed_paths,
    )
    return _paired_run(
        task,
        baseline=baseline,
        chips=chips,
        arm_order=("baseline", "chips"),
    )


def _fresh_runner(
    factory: Callable[[], Callable],
    *,
    seen: list[Callable],
    kind: str,
) -> Callable:
    runner = factory()
    if any(runner is existing for existing in seen):
        raise ValueError(f"counterbalanced replay requires a fresh {kind} instance per arm")
    seen.append(runner)
    return runner


def _mean_observed_delta(first: int | None, second: int | None) -> float | None:
    """Average only order-balanced telemetry observed in both pairs."""
    if first is None or second is None:
        return None
    return (first + second) / 2


def _mean_comparison(
    task_id: str,
    first: RunComparison,
    second: RunComparison,
) -> CounterbalancedComparison:
    return CounterbalancedComparison(
        task_id=task_id,
        file_recall_delta=(first.file_recall_delta + second.file_recall_delta) / 2,
        test_recall_delta=(first.test_recall_delta + second.test_recall_delta) / 2,
        tool_call_delta=_mean_observed_delta(
            first.tool_call_delta, second.tool_call_delta
        ),
        elapsed_seconds_delta=(first.elapsed_seconds_delta + second.elapsed_seconds_delta) / 2,
        verification_pass_delta=(first.verification_pass_delta + second.verification_pass_delta) / 2,
        completion_delta=(first.completion_delta + second.completion_delta) / 2,
        input_tokens_delta=_mean_observed_delta(
            first.input_tokens_delta, second.input_tokens_delta
        ),
        output_tokens_delta=_mean_observed_delta(
            first.output_tokens_delta, second.output_tokens_delta
        ),
        cached_tokens_delta=_mean_observed_delta(
            first.cached_tokens_delta, second.cached_tokens_delta
        ),
        tool_errors_delta=_mean_observed_delta(
            first.tool_errors_delta, second.tool_errors_delta
        ),
        repair_loops_delta=_mean_observed_delta(
            first.repair_loops_delta, second.repair_loops_delta
        ),
    )


def run_counterbalanced_replay(
    task: HistoricalTask,
    *,
    repository: Path,
    worktree_root: Path,
    compiler_factory: BriefCompilerFactory,
    agent_factory: AgentRunnerFactory,
    verifier_factory: VerifierRunnerFactory,
    run_command: CommandRunner = _run_command,
    observe_changed_paths: ChangedPathObserver = _observe_changed_paths,
) -> CounterbalancedReplayRun:
    """Run both arm orders with one fresh agent and verifier per isolated arm."""
    seen_compilers: list[Callable] = []
    seen_agents: list[Callable] = []
    seen_verifiers: list[Callable] = []

    def run_ordered_pair(arm_order: tuple[ReplayArm, ReplayArm]) -> PairedReplayRun:
        arm_results: dict[ReplayArm, AgentRun] = {}
        for arm in arm_order:
            compiler = _fresh_runner(compiler_factory, seen=seen_compilers, kind="compiler")
            agent = _fresh_runner(agent_factory, seen=seen_agents, kind="agent")
            verifier = _fresh_runner(verifier_factory, seen=seen_verifiers, kind="verifier")
            arm_results[arm] = _run_replay_arm(
                task,
                arm=arm,
                repository=repository,
                worktree_root=worktree_root,
                compiler=compiler,  # type: ignore[arg-type]
                agent=agent,  # type: ignore[arg-type]
                verifier=verifier,  # type: ignore[arg-type]
                run_command=run_command,
                observe_changed_paths=observe_changed_paths,
            )
        return _paired_run(
            task,
            baseline=arm_results["baseline"],
            chips=arm_results["chips"],
            arm_order=arm_order,
        )

    baseline_then_chips = run_ordered_pair(("baseline", "chips"))
    chips_then_baseline = run_ordered_pair(("chips", "baseline"))
    return CounterbalancedReplayRun(
        task_id=task.task_id,
        baseline_then_chips=baseline_then_chips,
        chips_then_baseline=chips_then_baseline,
        comparison=_mean_comparison(
            task.task_id,
            baseline_then_chips.comparison,
            chips_then_baseline.comparison,
        ),
    )


def run_isolated_counterbalanced_replay(
    task: HistoricalTask,
    *,
    repository: Path,
    worktree_root: Path,
    evidence: PreFixEvidence,
    session_factory: ReplayArmSessionFactory,
    run_command: CommandRunner = _run_command,
    observe_changed_paths: ChangedPathObserver = _observe_changed_paths,
    worktree_revision: WorktreeRevisionResolver = _worktree_revision,
) -> CounterbalancedReplayRun:
    """Run order-balanced arms through independently provisioned external sessions."""
    if task.task_id != evidence.task_id or task.pre_fix_revision != evidence.pre_fix_revision:
        raise ValueError("isolated replay requires task-specific pre-fix evidence")

    seen_session_ids: set[str] = set()
    seen_evidence_store_ids: set[str] = set()

    def run_arm(arm: ReplayArm) -> AgentRun:
        def action(worktree: Path) -> AgentRun:
            if worktree_revision(worktree) != task.pre_fix_revision:
                raise ValueError("isolated replay worktree is not at the pre-fix revision")
            request = ReplayArmRequest(task=task, arm=arm, worktree=worktree, evidence=evidence)
            session = session_factory(request)
            try:
                if session.evidence != evidence:
                    raise ValueError("replay arm session evidence does not match the provisioned target")
                if session.session_id in seen_session_ids:
                    raise ValueError("isolated replay requires a fresh session per arm")
                if session.evidence_store_id in seen_evidence_store_ids:
                    raise ValueError("isolated replay requires a fresh evidence store per arm")
                seen_session_ids.add(session.session_id)
                seen_evidence_store_ids.add(session.evidence_store_id)
                brief = session.compiler(_compiler_input(task), worktree) if arm == "chips" else None
                execution = session.agent(_agent_input(task, worktree, brief))
                changed_paths = observe_changed_paths(worktree, task.pre_fix_revision)
                verifier_evidence = session.verifier(worktree)
                if not isinstance(execution, AgentExecution):
                    raise RuntimeError(f"{arm} agent did not return an AgentExecution")
                if not isinstance(verifier_evidence, VerificationEvidence):
                    raise RuntimeError(f"{arm} verifier did not return VerificationEvidence")
                return AgentRun(
                    task_id=task.task_id,
                    arm=arm,
                    file_recall=_recall(task.expected_paths, changed_paths),
                    test_recall=_recall(
                        task.relevant_tests,
                        tuple(item.test_path for item in verifier_evidence.executed_tests),
                    ),
                    tool_calls=execution.tool_calls,
                    elapsed_seconds=execution.elapsed_seconds,
                    verification_passed=verifier_evidence.verification.outcome == "accepted",
                    completed=execution.completed,
                    input_tokens=execution.input_tokens,
                    output_tokens=execution.output_tokens,
                    cached_tokens=execution.cached_tokens,
                    tool_errors=execution.tool_errors,
                    repair_loops=execution.repair_loops,
                )
            finally:
                session.close()

        _, result = _run_in_worktree(
            task,
            repository=repository,
            worktree_root=worktree_root,
            run_command=run_command,
            action=action,
        )
        return result

    def run_ordered_pair(arm_order: tuple[ReplayArm, ReplayArm]) -> PairedReplayRun:
        arm_results = {arm: run_arm(arm) for arm in arm_order}
        return _paired_run(
            task,
            baseline=arm_results["baseline"],
            chips=arm_results["chips"],
            arm_order=arm_order,
        )

    baseline_then_chips = run_ordered_pair(("baseline", "chips"))
    chips_then_baseline = run_ordered_pair(("chips", "baseline"))
    return CounterbalancedReplayRun(
        task_id=task.task_id,
        baseline_then_chips=baseline_then_chips,
        chips_then_baseline=chips_then_baseline,
        comparison=_mean_comparison(
            task.task_id,
            baseline_then_chips.comparison,
            chips_then_baseline.comparison,
        ),
    )
