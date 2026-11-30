"""Pure, isolated, counterbalanced execution for a forward usefulness pilot."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeVar
from uuid import uuid4

from chips.compiler.models import ContextBrief
from chips.compiler.agent_brief import agent_brief_sha256, context_brief_to_agent_projection
from chips.evaluation.execution import AgentExecution
from chips.evaluation.forward import ForwardTask, ForwardVerificationEvidence, PersistedBrief


ForwardArm = Literal["baseline", "chips"]
CommandRunner = Callable[[list[str]], None]
ChangedPathObserver = Callable[[Path, str], tuple[str, ...]]
WorktreeRevisionResolver = Callable[[Path], str]
WorktreeResult = TypeVar("WorktreeResult")

_OPTIONAL_METRICS = (
    "tool_calls",
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "tool_errors",
    "repair_loops",
)


@dataclass(frozen=True, slots=True)
class ForwardAgentInput:
    """The task context passed to exactly one baseline or CHIPS session."""

    task: ForwardTask
    worktree: Path
    brief: ContextBrief | None


@dataclass(frozen=True, slots=True)
class ForwardArmRequest:
    task: ForwardTask
    arm: ForwardArm
    worktree: Path
    persisted_brief: PersistedBrief | None


@dataclass(frozen=True, slots=True)
class ForwardArmSession:
    """Fresh external harness session; it owns its cleanup function."""

    session_id: str
    evidence_store_id: str
    run: Callable[[ForwardAgentInput], AgentExecution]
    verify: Callable[[Path, tuple[str, ...]], ForwardVerificationEvidence]
    close: Callable[[], None]

    def __post_init__(self) -> None:
        if not self.session_id or not self.evidence_store_id:
            raise ValueError("forward arm session requires session and evidence-store identities")


@dataclass(frozen=True, slots=True)
class ForwardArmResult:
    arm: ForwardArm
    changed_paths: tuple[str, ...]
    execution: AgentExecution
    verification: ForwardVerificationEvidence
    accepted: bool


@dataclass(frozen=True, slots=True)
class ForwardPairedResult:
    baseline: ForwardArmResult
    chips: ForwardArmResult
    arm_order: tuple[ForwardArm, ForwardArm]


@dataclass(frozen=True, slots=True)
class ForwardCounterbalancedComparison:
    acceptance_delta: float
    tool_calls_delta: float | None
    elapsed_seconds_delta: float
    input_tokens_delta: float | None = None
    output_tokens_delta: float | None = None
    cached_tokens_delta: float | None = None
    tool_errors_delta: float | None = None
    repair_loops_delta: float | None = None


@dataclass(frozen=True, slots=True)
class CounterbalancedForwardPilot:
    task: ForwardTask
    persisted_brief: PersistedBrief
    baseline_then_chips: ForwardPairedResult
    chips_then_baseline: ForwardPairedResult
    comparison: ForwardCounterbalancedComparison


PersistedBriefResolver = Callable[[ForwardTask, str], PersistedBrief | None]
ForwardArmSessionFactory = Callable[[ForwardArmRequest], ForwardArmSession]


def _run_command(command: list[str]) -> None:
    subprocess.run(command, check=True)


def _resolve_worktree_revision(worktree: Path) -> str:
    """Read the checked-out commit rather than trusting `worktree add` arguments."""

    result = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
        timeout=5,
    )
    revision = result.stdout.strip()
    if not revision:
        raise ValueError("worktree revision resolver returned an empty revision")
    return revision


def _worktree_path(root: Path, task: ForwardTask) -> Path:
    safe_task_id = re.sub(r"[^A-Za-z0-9._-]+", "-", task.task_id).strip("-") or "task"
    resolved_root = root.resolve()
    path = (resolved_root / f"{safe_task_id}-{uuid4().hex}").resolve()
    if resolved_root not in path.parents:
        raise RuntimeError("forward worktree path escaped the configured root")
    return path


def _run_in_worktree(
    task: ForwardTask,
    *,
    repository: Path,
    worktree_root: Path,
    run_command: CommandRunner,
    resolve_worktree_revision: WorktreeRevisionResolver,
    action: Callable[[Path], WorktreeResult],
) -> WorktreeResult:
    worktree_root.mkdir(parents=True, exist_ok=True)
    worktree = _worktree_path(worktree_root, task)
    repository = repository.resolve()
    run_command(["git", "-C", str(repository), "worktree", "add", "--detach", str(worktree), task.base_revision])
    try:
        if resolve_worktree_revision(worktree) != task.base_revision:
            raise ValueError("worktree revision does not match the forward task base revision")
        return action(worktree)
    finally:
        run_command(["git", "-C", str(repository), "worktree", "remove", "--force", str(worktree)])


def _validate_persisted_brief(
    task: ForwardTask,
    expected: PersistedBrief,
    resolver: PersistedBriefResolver,
) -> PersistedBrief:
    resolved = resolver(task, expected.brief_artifact_id)
    if resolved is None or not isinstance(resolved, PersistedBrief):
        raise ValueError("persisted brief resolution failed")
    if (
        resolved.brief_artifact_id != expected.brief_artifact_id
        or resolved.brief.brief_id != expected.brief.brief_id
        or resolved.task != task
        or resolved.base_revision != task.base_revision
        or (
            (
                expected.compiler_build_identity is None
                and resolved.compiler_revision != task.base_revision
            )
            or (
                expected.compiler_build_identity is not None
                and (
                    resolved.compiler_revision is not None
                    or resolved.compiler_build_identity != expected.compiler_build_identity
                )
            )
        )
    ):
        raise ValueError("persisted brief resolution does not match the requested task identity")
    if expected.compiler_build_identity is not None:
        if agent_brief_sha256(context_brief_to_agent_projection(resolved.brief)) != agent_brief_sha256(
            context_brief_to_agent_projection(expected.brief)
        ):
            raise ValueError("persisted brief projection differs from the audited payload")
    return resolved


def _normalize_changed_paths(paths: tuple[str, ...]) -> tuple[str, ...]:
    normalized = tuple(path.replace("\\", "/") for path in paths)
    if any(
        not path
        or path.startswith("/")
        or path.startswith("../")
        or "/../" in path
        for path in normalized
    ):
        raise ValueError("changed paths must be repository-relative POSIX values")
    return tuple(sorted(set(normalized)))


def _run_arm(
    task: ForwardTask,
    *,
    arm: ForwardArm,
    persisted_brief: PersistedBrief,
    repository: Path,
    worktree_root: Path,
    session_factory: ForwardArmSessionFactory,
    run_command: CommandRunner,
    resolve_worktree_revision: WorktreeRevisionResolver,
    observe_changed_paths: ChangedPathObserver,
    session_ids: set[str],
    evidence_store_ids: set[str],
) -> ForwardArmResult:
    def action(worktree: Path) -> ForwardArmResult:
        session = session_factory(
            ForwardArmRequest(
                task=task,
                arm=arm,
                worktree=worktree,
                persisted_brief=persisted_brief if arm == "chips" else None,
            )
        )
        try:
            if session.session_id in session_ids:
                raise ValueError("forward pilot requires a fresh session for every arm")
            if session.evidence_store_id in evidence_store_ids:
                raise ValueError("forward pilot requires a fresh evidence store for every arm")
            session_ids.add(session.session_id)
            evidence_store_ids.add(session.evidence_store_id)
            input_brief = persisted_brief.brief if arm == "chips" else None
            execution = session.run(ForwardAgentInput(task=task, worktree=worktree, brief=input_brief))
            if not isinstance(execution, AgentExecution):
                raise RuntimeError(f"{arm} session did not return AgentExecution")
            changed_paths = _normalize_changed_paths(observe_changed_paths(worktree, task.base_revision))
            evidence = session.verify(worktree, changed_paths)
            if not isinstance(evidence, ForwardVerificationEvidence):
                raise RuntimeError(f"{arm} session did not return ForwardVerificationEvidence")
            return ForwardArmResult(
                arm=arm,
                changed_paths=changed_paths,
                execution=execution,
                verification=evidence,
                accepted=execution.completed and evidence.is_accepted_for(task),
            )
        finally:
            session.close()

    return _run_in_worktree(
        task,
        repository=repository,
        worktree_root=worktree_root,
        run_command=run_command,
        resolve_worktree_revision=resolve_worktree_revision,
        action=action,
    )


def _paired_result(
    first: ForwardArmResult,
    second: ForwardArmResult,
    order: tuple[ForwardArm, ForwardArm],
) -> ForwardPairedResult:
    by_arm = {first.arm: first, second.arm: second}
    return ForwardPairedResult(baseline=by_arm["baseline"], chips=by_arm["chips"], arm_order=order)


def _mean_delta(
    first: ForwardPairedResult,
    second: ForwardPairedResult,
    metric: str,
) -> float | None:
    deltas: list[float] = []
    for pair in (first, second):
        baseline = getattr(pair.baseline.execution, metric)
        chips = getattr(pair.chips.execution, metric)
        if baseline is None or chips is None:
            return None
        deltas.append(float(chips - baseline))
    return sum(deltas) / len(deltas)


def _comparison(
    first: ForwardPairedResult,
    second: ForwardPairedResult,
) -> ForwardCounterbalancedComparison:
    pairs = (first, second)
    return ForwardCounterbalancedComparison(
        acceptance_delta=sum(float(pair.chips.accepted) - float(pair.baseline.accepted) for pair in pairs) / 2,
        elapsed_seconds_delta=sum(
            pair.chips.execution.elapsed_seconds - pair.baseline.execution.elapsed_seconds for pair in pairs
        ) / 2,
        **{metric + "_delta": _mean_delta(first, second, metric) for metric in _OPTIONAL_METRICS},
    )


def run_counterbalanced_forward_pilot(
    task: ForwardTask,
    *,
    persisted_brief: PersistedBrief,
    repository: Path,
    worktree_root: Path,
    resolve_persisted_brief: PersistedBriefResolver,
    session_factory: ForwardArmSessionFactory,
    run_command: CommandRunner = _run_command,
    resolve_worktree_revision: WorktreeRevisionResolver = _resolve_worktree_revision,
    observe_changed_paths: ChangedPathObserver,
) -> CounterbalancedForwardPilot:
    """Execute four isolated forward arms without compiling or persisting anything."""

    resolved_brief = _validate_persisted_brief(task, persisted_brief, resolve_persisted_brief)
    session_ids: set[str] = set()
    evidence_store_ids: set[str] = set()
    first_order: tuple[ForwardArm, ForwardArm] = ("baseline", "chips")
    second_order: tuple[ForwardArm, ForwardArm] = ("chips", "baseline")

    first = tuple(
        _run_arm(
            task,
            arm=arm,
            persisted_brief=resolved_brief,
            repository=repository,
            worktree_root=worktree_root,
            session_factory=session_factory,
            run_command=run_command,
            resolve_worktree_revision=resolve_worktree_revision,
            observe_changed_paths=observe_changed_paths,
            session_ids=session_ids,
            evidence_store_ids=evidence_store_ids,
        )
        for arm in first_order
    )
    second = tuple(
        _run_arm(
            task,
            arm=arm,
            persisted_brief=resolved_brief,
            repository=repository,
            worktree_root=worktree_root,
            session_factory=session_factory,
            run_command=run_command,
            resolve_worktree_revision=resolve_worktree_revision,
            observe_changed_paths=observe_changed_paths,
            session_ids=session_ids,
            evidence_store_ids=evidence_store_ids,
        )
        for arm in second_order
    )
    baseline_then_chips = _paired_result(first[0], first[1], first_order)
    chips_then_baseline = _paired_result(second[0], second[1], second_order)
    return CounterbalancedForwardPilot(
        task=task,
        persisted_brief=resolved_brief,
        baseline_then_chips=baseline_then_chips,
        chips_then_baseline=chips_then_baseline,
        comparison=_comparison(baseline_then_chips, chips_then_baseline),
    )
