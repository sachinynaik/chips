"""One immutable-source orchestration path for a forward usefulness pilot."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path

from chips.evaluation.environment import ReplayDatabaseTarget
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_baseline import ForwardBaseline, GitRunner, isolated_forward_baseline
from chips.evaluation.forward_execution import (
    ChangedPathObserver,
    CounterbalancedForwardPilot,
    ForwardArmSessionFactory,
    PersistedBriefResolver,
    run_counterbalanced_forward_pilot,
)
from chips.evaluation.runtime import ForwardTaskEvidence, ReplayRuntimeConfig, provision_forward_task_evidence
from chips.evaluation.forward_relevance import assert_brief_relevance


BaselineFactory = Callable[..., AbstractContextManager[ForwardBaseline]]
EvidenceProvisioner = Callable[..., ForwardTaskEvidence]
PersistedBriefPreparer = Callable[[ForwardTask, ForwardTaskEvidence], PersistedBrief]
ForwardPilotDispatcher = Callable[..., CounterbalancedForwardPilot]
ForwardPreDispatchCheck = Callable[[ForwardTask, ForwardTaskEvidence, PersistedBrief], None]


@dataclass(frozen=True, slots=True)
class CleanForwardPilotRun:
    """The four-arm comparison and every source-bound artifact it depended on."""

    baseline_repository: Path
    base_revision: str
    evidence_target: ReplayDatabaseTarget
    harvested_count: int
    persisted_brief: PersistedBrief
    pilot: CounterbalancedForwardPilot


def run_clean_forward_pilot(
    task: ForwardTask,
    *,
    repository: Path,
    baseline_worktree_root: Path,
    arm_worktree_root: Path,
    runtime_config: ReplayRuntimeConfig,
    prepare_persisted_brief: PersistedBriefPreparer,
    resolve_persisted_brief: PersistedBriefResolver,
    session_factory: ForwardArmSessionFactory,
    observe_changed_paths: ChangedPathObserver,
    git_runner: GitRunner | None = None,
    baseline_factory: BaselineFactory = isolated_forward_baseline,
    provision_evidence: EvidenceProvisioner = provision_forward_task_evidence,
    dispatch_pilot: ForwardPilotDispatcher = run_counterbalanced_forward_pilot,
    pre_dispatch: ForwardPreDispatchCheck | None = None,
) -> CleanForwardPilotRun:
    """Run every forward-pilot stage from one clean, detached baseline snapshot."""
    baseline_kwargs: dict[str, object] = {
        "task": task,
        "repository": repository,
        "worktree_root": baseline_worktree_root,
    }
    if git_runner is not None:
        baseline_kwargs["run_command"] = git_runner

    with baseline_factory(**baseline_kwargs) as baseline:
        _assert_arm_worktree_root_is_separate(baseline, arm_worktree_root)
        evidence = provision_evidence(task, baseline=baseline, config=runtime_config)
        _validate_evidence_baseline(task, baseline, evidence)
        persisted_brief = prepare_persisted_brief(task, evidence)
        assert_brief_relevance(task, persisted_brief)
        if pre_dispatch is not None:
            pre_dispatch(task, evidence, persisted_brief)
        pilot = dispatch_pilot(
            task,
            persisted_brief=persisted_brief,
            repository=baseline.worktree,
            worktree_root=arm_worktree_root,
            resolve_persisted_brief=resolve_persisted_brief,
            session_factory=session_factory,
            observe_changed_paths=observe_changed_paths,
        )
        return CleanForwardPilotRun(
            baseline_repository=baseline.repository,
            base_revision=baseline.base_revision,
            evidence_target=evidence.target,
            harvested_count=evidence.harvested_count,
            persisted_brief=persisted_brief,
            pilot=pilot,
        )


def _validate_evidence_baseline(
    task: ForwardTask,
    baseline: ForwardBaseline,
    evidence: ForwardTaskEvidence,
) -> None:
    if (
        evidence.task_id != task.task_id
        or evidence.base_revision != task.base_revision
        or evidence.worktree != baseline.worktree
    ):
        raise ValueError("forward evidence must be bound to the same validated baseline worktree")


def _assert_arm_worktree_root_is_separate(baseline: ForwardBaseline, arm_worktree_root: Path) -> None:
    try:
        arm_worktree_root.resolve().relative_to(baseline.worktree.resolve())
    except ValueError:
        return
    raise ValueError("forward arm worktree root must not be inside the baseline worktree")
