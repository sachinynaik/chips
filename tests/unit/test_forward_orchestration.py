from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import pytest

from chips.evaluation.environment import ReplayDatabaseTarget
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_baseline import ForwardBaseline
from chips.evaluation.forward_execution import (
    CounterbalancedForwardPilot,
    ForwardArmRequest,
    ForwardArmSession,
)
from chips.evaluation.forward_orchestration import run_clean_forward_pilot
from chips.evaluation.runtime import ForwardTaskEvidence, ReplayRuntimeConfig


def _task() -> ForwardTask:
    return ForwardTask(
        task_id="forward-orchestration",
        task_text="Prove one immutable source reaches every pilot stage.",
        base_revision="a" * 40,
        acceptance_contract_artifact_id="contract:forward-orchestration",
        task_kind="feature",
        source_refs=("issue:forward-orchestration",),
    )


def _evidence(task: ForwardTask, worktree: Path) -> ForwardTaskEvidence:
    return ForwardTaskEvidence(
        task_id=task.task_id,
        base_revision=task.base_revision,
        target=cast(ReplayDatabaseTarget, object()),
        worktree=worktree,
        harvested_count=3,
    )


def test_orchestrator_uses_one_validated_baseline_for_evidence_brief_and_four_arm_dispatch(
    tmp_path: Path,
) -> None:
    task = _task()
    baseline = ForwardBaseline(
        task_id=task.task_id,
        repository=tmp_path / "clean-source",
        base_revision=task.base_revision,
        worktree=tmp_path / "baseline",
    )
    evidence = _evidence(task, baseline.worktree)
    persisted_brief = cast(PersistedBrief, object())
    pilot = cast(CounterbalancedForwardPilot, object())
    events: list[str] = []

    @contextmanager
    def baseline_factory(**kwargs: object) -> Generator[ForwardBaseline, None, None]:
        assert kwargs["task"] == task
        events.append("baseline-open")
        try:
            yield baseline
        finally:
            events.append("baseline-close")

    def provision(
        task_: ForwardTask, *, baseline: ForwardBaseline, config: ReplayRuntimeConfig
    ) -> ForwardTaskEvidence:
        assert task_ == task
        assert baseline.worktree == tmp_path / "baseline"
        assert config.database_url == "postgresql://example/chips_forward"
        events.append("evidence")
        return evidence

    def prepare(task_: ForwardTask, evidence_: ForwardTaskEvidence) -> PersistedBrief:
        assert task_ == task
        assert evidence_ is evidence
        events.append("brief")
        return persisted_brief

    def dispatch(task_: ForwardTask, **kwargs: object) -> CounterbalancedForwardPilot:
        assert task_ == task
        assert kwargs["persisted_brief"] is persisted_brief
        assert kwargs["repository"] == baseline.worktree
        assert kwargs["worktree_root"] == tmp_path / "arms"
        events.append("dispatch")
        return pilot

    result = run_clean_forward_pilot(
        task,
        repository=tmp_path / "shared-source",
        baseline_worktree_root=tmp_path / "baseline-root",
        arm_worktree_root=tmp_path / "arms",
        runtime_config=ReplayRuntimeConfig(database_url="postgresql://example/chips_forward"),
        prepare_persisted_brief=prepare,
        resolve_persisted_brief=cast(Callable[..., PersistedBrief], object()),
        session_factory=cast(Callable[[ForwardArmRequest], ForwardArmSession], object()),
        observe_changed_paths=cast(Callable[..., tuple[str, ...]], object()),
        baseline_factory=baseline_factory,
        provision_evidence=provision,
        dispatch_pilot=dispatch,
    )

    assert result.baseline_repository == baseline.repository
    assert result.base_revision == task.base_revision
    assert result.evidence_target is evidence.target
    assert result.harvested_count == evidence.harvested_count
    assert result.persisted_brief is persisted_brief
    assert result.pilot is pilot
    assert events == ["baseline-open", "evidence", "brief", "dispatch", "baseline-close"]


def test_orchestrator_rejects_evidence_not_bound_to_its_baseline_before_brief_creation(
    tmp_path: Path,
) -> None:
    task = _task()
    baseline = ForwardBaseline(
        task_id=task.task_id,
        repository=tmp_path / "clean-source",
        base_revision=task.base_revision,
        worktree=tmp_path / "baseline",
    )
    wrong_evidence = _evidence(task, tmp_path / "other-worktree")
    prepared = False

    @contextmanager
    def baseline_factory(**kwargs: object) -> Generator[ForwardBaseline, None, None]:
        yield baseline

    def provision(
        task_: ForwardTask, *, baseline: ForwardBaseline, config: ReplayRuntimeConfig
    ) -> ForwardTaskEvidence:
        return wrong_evidence

    def prepare(task_: ForwardTask, evidence_: ForwardTaskEvidence) -> PersistedBrief:
        nonlocal prepared
        prepared = True
        return cast(PersistedBrief, object())

    with pytest.raises(ValueError, match="same validated baseline worktree"):
        run_clean_forward_pilot(
            task,
            repository=tmp_path / "shared-source",
            baseline_worktree_root=tmp_path / "baseline-root",
            arm_worktree_root=tmp_path / "arms",
            runtime_config=ReplayRuntimeConfig(database_url="postgresql://example/chips_forward"),
            prepare_persisted_brief=prepare,
            resolve_persisted_brief=cast(Callable[..., PersistedBrief], object()),
            session_factory=cast(Callable[[ForwardArmRequest], ForwardArmSession], object()),
            observe_changed_paths=cast(Callable[..., tuple[str, ...]], object()),
            baseline_factory=baseline_factory,
            provision_evidence=provision,
            dispatch_pilot=cast(Callable[..., CounterbalancedForwardPilot], object()),
        )

    assert prepared is False


def test_orchestrator_closes_its_baseline_when_brief_preparation_fails(tmp_path: Path) -> None:
    task = _task()
    baseline = ForwardBaseline(
        task_id=task.task_id,
        repository=tmp_path / "clean-source",
        base_revision=task.base_revision,
        worktree=tmp_path / "baseline",
    )
    events: list[str] = []

    @contextmanager
    def baseline_factory(**kwargs: object) -> Generator[ForwardBaseline, None, None]:
        events.append("open")
        try:
            yield baseline
        finally:
            events.append("close")

    def provision(
        task_: ForwardTask, *, baseline: ForwardBaseline, config: ReplayRuntimeConfig
    ) -> ForwardTaskEvidence:
        events.append("evidence")
        return _evidence(task, baseline.worktree)

    def prepare(task_: ForwardTask, evidence_: ForwardTaskEvidence) -> PersistedBrief:
        events.append("brief")
        raise RuntimeError("brief persistence failed")

    with pytest.raises(RuntimeError, match="brief persistence failed"):
        run_clean_forward_pilot(
            task,
            repository=tmp_path / "shared-source",
            baseline_worktree_root=tmp_path / "baseline-root",
            arm_worktree_root=tmp_path / "arms",
            runtime_config=ReplayRuntimeConfig(database_url="postgresql://example/chips_forward"),
            prepare_persisted_brief=prepare,
            resolve_persisted_brief=cast(Callable[..., PersistedBrief], object()),
            session_factory=cast(Callable[[ForwardArmRequest], ForwardArmSession], object()),
            observe_changed_paths=cast(Callable[..., tuple[str, ...]], object()),
            baseline_factory=baseline_factory,
            provision_evidence=provision,
            dispatch_pilot=cast(Callable[..., CounterbalancedForwardPilot], object()),
        )

    assert events == ["open", "evidence", "brief", "close"]


def test_orchestrator_stops_before_dispatch_when_preflight_rejects(tmp_path: Path) -> None:
    task = _task()
    baseline = ForwardBaseline(task.task_id, tmp_path / "source", task.base_revision, tmp_path / "base")
    evidence = _evidence(task, baseline.worktree)
    persisted = cast(PersistedBrief, object())

    @contextmanager
    def baseline_factory(**kwargs: object) -> Generator[ForwardBaseline, None, None]:
        yield baseline

    with pytest.raises(RuntimeError, match="baseline is not verifier-clean"):
        run_clean_forward_pilot(
            task,
            repository=tmp_path / "source",
            baseline_worktree_root=tmp_path / "baselines",
            arm_worktree_root=tmp_path / "arms",
            runtime_config=ReplayRuntimeConfig(database_url="postgresql://example/chips_forward"),
            prepare_persisted_brief=lambda task_, evidence_: persisted,
            resolve_persisted_brief=cast(Callable[..., PersistedBrief], object()),
            session_factory=cast(Callable[[ForwardArmRequest], ForwardArmSession], object()),
            observe_changed_paths=cast(Callable[..., tuple[str, ...]], object()),
            baseline_factory=baseline_factory,
            provision_evidence=lambda task_, **kwargs: evidence,
            dispatch_pilot=lambda task_, **kwargs: pytest.fail("must not dispatch an agent arm"),
            pre_dispatch=lambda task_, evidence_, persisted_: (_ for _ in ()).throw(
                RuntimeError("baseline is not verifier-clean")
            ),
        )


def test_orchestrator_rejects_arm_worktrees_nested_inside_the_baseline(tmp_path: Path) -> None:
    task = _task()
    baseline = ForwardBaseline(
        task_id=task.task_id,
        repository=tmp_path / "clean-source",
        base_revision=task.base_revision,
        worktree=tmp_path / "baseline",
    )
    provisioned = False

    @contextmanager
    def baseline_factory(**kwargs: object) -> Generator[ForwardBaseline, None, None]:
        yield baseline

    def provision(
        task_: ForwardTask, *, baseline: ForwardBaseline, config: ReplayRuntimeConfig
    ) -> ForwardTaskEvidence:
        nonlocal provisioned
        provisioned = True
        return _evidence(task, baseline.worktree)

    with pytest.raises(ValueError, match="must not be inside the baseline"):
        run_clean_forward_pilot(
            task,
            repository=tmp_path / "shared-source",
            baseline_worktree_root=tmp_path / "baseline-root",
            arm_worktree_root=baseline.worktree / "arms",
            runtime_config=ReplayRuntimeConfig(database_url="postgresql://example/chips_forward"),
            prepare_persisted_brief=cast(Callable[..., PersistedBrief], object()),
            resolve_persisted_brief=cast(Callable[..., PersistedBrief], object()),
            session_factory=cast(Callable[[ForwardArmRequest], ForwardArmSession], object()),
            observe_changed_paths=cast(Callable[..., tuple[str, ...]], object()),
            baseline_factory=baseline_factory,
            provision_evidence=provision,
            dispatch_pilot=cast(Callable[..., CounterbalancedForwardPilot], object()),
        )

    assert provisioned is False
