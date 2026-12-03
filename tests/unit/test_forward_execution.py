from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from chips.compiler.models import ContextBrief, RetrievedItems
from chips.compiler.verification import VerificationCheck, VerificationResult
from chips.evaluation.execution import AgentExecution
from chips.evaluation.forward import (
    ForwardTask,
    ForwardVerificationEvidence,
    PersistedBrief,
)
from chips.evaluation.forward_execution import (
    ForwardArmSession,
    run_counterbalanced_forward_pilot,
)


def _task() -> ForwardTask:
    return ForwardTask(
        task_id="forward-pilot-1",
        task_text="Add an isolated forward evaluator.",
        base_revision="base-sha",
        acceptance_contract_artifact_id="contract:forward-pilot-1",
        task_kind="feature",
        source_refs=("issue:forward-pilot-1",),
        requires_property_evidence=True,
        requires_mutation_evidence=True,
    )


def _brief(task: ForwardTask) -> PersistedBrief:
    brief = ContextBrief(
        brief_id=uuid4(),
        task=task.task_text,
        scope="evaluation",
        generated_at=datetime.now(UTC),
        latency_ms=1,
        task_kind=task.task_kind,
        retrieved=RetrievedItems(),
        ranked_signals=[],
        hard_constraints=[],
        compressed_context="grounded context",
    )
    return PersistedBrief(
        task=task,
        brief=brief,
        base_revision=task.base_revision,
        brief_artifact_id=f"brief:{brief.brief_id}",
        compiler_revision=task.base_revision,
    )


def _evidence(*, status: str = "passed") -> ForwardVerificationEvidence:
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="verifier",
                kind="test",
                status=status,  # type: ignore[arg-type]
                source_artifact_ids=("property:forward", "mutation:forward"),
            )
        ]
    )
    return ForwardVerificationEvidence(
        verification=verification,
        property_test_artifact_ids=("property:forward",),
        mutation_test_artifact_ids=("mutation:forward",),
        changed_path_artifact_id="changed-paths:forward",
    )


def _run(
    task: ForwardTask,
    brief: PersistedBrief,
    *,
    session_factory,
    resolver=None,
    worktree_revision_resolver=None,
    observed_paths=None,
):
    return run_counterbalanced_forward_pilot(
        task,
        persisted_brief=brief,
        repository=Path("repository"),
        worktree_root=Path("worktrees"),
        resolve_persisted_brief=resolver or (lambda task, artifact_id: brief),
        session_factory=session_factory,
        run_command=lambda command: None,
        resolve_worktree_revision=worktree_revision_resolver or (lambda worktree: task.base_revision),
        observe_changed_paths=observed_paths or (lambda worktree, base_revision: ("src/chips/evaluation/forward.py",)),
    )


def test_dispatches_four_counterbalanced_arms_with_unique_closed_sessions_and_stores() -> None:
    task = _task()
    brief = _brief(task)
    order: list[str] = []
    closed: list[str] = []
    requests = []

    def session_factory(request):
        requests.append(request)
        index = len(requests)

        def run(agent_input):
            order.append(request.arm)
            assert agent_input.brief is (brief.brief if request.arm == "chips" else None)
            return AgentExecution(
                tool_calls=index,
                elapsed_seconds=float(index),
                completed=True,
                input_tokens=index * 10,
            )

        return ForwardArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            run=run,
            verify=lambda worktree, changed_paths: _evidence(),
            close=lambda: closed.append(f"session-{index}"),
        )

    result = _run(task, brief, session_factory=session_factory)

    assert order == ["baseline", "chips", "chips", "baseline"]
    assert [request.arm for request in requests] == order
    assert [request.persisted_brief for request in requests] == [
        None,
        brief,
        brief,
        None,
    ]
    assert len({request.worktree for request in requests}) == 4
    assert closed == ["session-1", "session-2", "session-3", "session-4"]
    assert result.baseline_then_chips.arm_order == ("baseline", "chips")
    assert result.chips_then_baseline.arm_order == ("chips", "baseline")


@pytest.mark.parametrize("resolved", [None, "mismatch", "stale"])
def test_missing_mismatched_or_stale_brief_fails_before_session_creation(resolved) -> None:
    task = _task()
    brief = _brief(task)
    sessions_started = False

    def resolver(forward_task, artifact_id):
        if resolved is None:
            return None
        if resolved == "mismatch":
            other = _brief(task)
            return other
        stale_task = ForwardTask(
            task_id=task.task_id,
            task_text=task.task_text,
            base_revision="stale-sha",
            acceptance_contract_artifact_id=task.acceptance_contract_artifact_id,
            task_kind=task.task_kind,
            source_refs=task.source_refs,
            requires_property_evidence=task.requires_property_evidence,
            requires_mutation_evidence=task.requires_mutation_evidence,
        )
        return PersistedBrief(
            task=stale_task,
            brief=brief.brief,
            base_revision=stale_task.base_revision,
            brief_artifact_id=f"brief:{brief.brief.brief_id}",
            compiler_revision=stale_task.base_revision,
        )

    def session_factory(request):
        nonlocal sessions_started
        sessions_started = True
        raise AssertionError("must not start a session")

    with pytest.raises(ValueError, match="persisted brief"):
        _run(task, brief, resolver=resolver, session_factory=session_factory)

    assert sessions_started is False


def test_reused_session_or_store_fails_closed_and_closes_acquired_session() -> None:
    task = _task()
    brief = _brief(task)
    closed: list[str] = []

    def shared_run(agent_input):
        return AgentExecution(1, 1.0, True)

    def session_factory(request):
        index = len(closed) + 1
        return ForwardArmSession(
            session_id="shared-session",
            evidence_store_id=f"store-{index}",
            run=shared_run,
            verify=lambda worktree, changed_paths: _evidence(),
            close=lambda: closed.append("closed"),
        )

    with pytest.raises(ValueError, match="fresh session"):
        _run(task, brief, session_factory=session_factory)

    assert closed == ["closed", "closed"]


@pytest.mark.parametrize("status", ["failed", "unavailable"])
def test_failed_or_missing_verifier_evidence_never_accepts_an_arm(status: str) -> None:
    task = _task()
    brief = _brief(task)
    index = 0

    def session_factory(request):
        nonlocal index
        index += 1
        return ForwardArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            run=lambda agent_input: AgentExecution(1, 1.0, True),
            verify=lambda worktree, changed_paths: _evidence(status=status),
            close=lambda: None,
        )

    result = _run(task, brief, session_factory=session_factory)

    assert result.baseline_then_chips.baseline.accepted is False
    assert result.baseline_then_chips.chips.accepted is False


def test_incomplete_agent_execution_never_accepts_an_arm() -> None:
    task = _task()
    brief = _brief(task)
    index = 0

    def session_factory(request):
        nonlocal index
        index += 1
        return ForwardArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            run=lambda agent_input: AgentExecution(1, 1.0, False),
            verify=lambda worktree, changed_paths: _evidence(),
            close=lambda: None,
        )

    result = _run(task, brief, session_factory=session_factory)

    assert result.baseline_then_chips.baseline.accepted is False
    assert result.baseline_then_chips.chips.accepted is False


def test_missing_tool_telemetry_leaves_counterbalanced_delta_unavailable() -> None:
    task = _task()
    brief = _brief(task)
    index = 0

    def session_factory(request):
        nonlocal index
        index += 1
        return ForwardArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            run=lambda agent_input: AgentExecution(None, 1.0, True),
            verify=lambda worktree, changed_paths: _evidence(),
            close=lambda: None,
        )

    result = _run(task, brief, session_factory=session_factory)

    assert result.comparison.tool_calls_delta is None


def test_missing_task_required_verifier_artifacts_never_accept_an_arm() -> None:
    task = _task()
    brief = _brief(task)
    index = 0

    def session_factory(request):
        nonlocal index
        index += 1
        verification = VerificationResult.from_checks(
            [
                VerificationCheck(
                    check_id="verifier",
                    kind="test",
                    status="passed",
                    source_artifact_ids=("test:forward",),
                )
            ]
        )
        return ForwardArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            run=lambda agent_input: AgentExecution(1, 1.0, True),
            verify=lambda worktree, changed_paths: ForwardVerificationEvidence(
                verification=verification,
                changed_path_artifact_id="changed-paths:forward",
            ),
            close=lambda: None,
        )

    result = _run(task, brief, session_factory=session_factory)

    assert result.baseline_then_chips.baseline.accepted is False
    assert result.baseline_then_chips.chips.accepted is False


def test_retains_only_repository_relative_posix_changed_paths() -> None:
    task = _task()
    brief = _brief(task)
    index = 0

    def session_factory(request):
        nonlocal index
        index += 1
        return ForwardArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            run=lambda agent_input: AgentExecution(1, 1.0, True),
            verify=lambda worktree, changed_paths: _evidence(),
            close=lambda: None,
        )

    result = _run(
        task,
        brief,
        session_factory=session_factory,
        observed_paths=lambda worktree, base_revision: ("src\\chips\\evaluation\\forward.py",),
    )

    assert result.baseline_then_chips.baseline.changed_paths == ("src/chips/evaluation/forward.py",)


def test_verifier_receives_the_same_preverification_changed_path_snapshot_as_the_result() -> None:
    task = _task()
    brief = _brief(task)
    observed_by_verifier: list[tuple[str, ...]] = []
    index = 0

    def session_factory(request):
        nonlocal index
        index += 1
        return ForwardArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            run=lambda agent_input: AgentExecution(1, 1.0, True),
            verify=lambda worktree, changed_paths: (
                observed_by_verifier.append(changed_paths) or _evidence()
            ),
            close=lambda: None,
        )

    result = _run(
        task,
        brief,
        session_factory=session_factory,
        observed_paths=lambda worktree, base_revision: ("src/chips/evaluation/forward.py",),
    )

    assert observed_by_verifier == [("src/chips/evaluation/forward.py",)] * 4
    assert result.baseline_then_chips.baseline.changed_paths == observed_by_verifier[0]


def test_optional_telemetry_requires_both_ordered_pairs() -> None:
    task = _task()
    brief = _brief(task)
    executions = iter(
        [
            AgentExecution(10, 10.0, True, input_tokens=100),
            AgentExecution(8, 8.0, True, input_tokens=80),
            AgentExecution(7, 7.0, True, input_tokens=70),
            AgentExecution(9, 9.0, True, input_tokens=None),
        ]
    )
    index = 0

    def session_factory(request):
        nonlocal index
        index += 1
        return ForwardArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            run=lambda agent_input: next(executions),
            verify=lambda worktree, changed_paths: _evidence(),
            close=lambda: None,
        )

    result = _run(task, brief, session_factory=session_factory)

    assert result.comparison.tool_calls_delta == -2.0
    assert result.comparison.elapsed_seconds_delta == -2.0
    assert result.comparison.input_tokens_delta is None


def test_mismatched_worktree_revision_fails_before_session_creation_and_removes_worktree() -> None:
    task = _task()
    brief = _brief(task)
    commands: list[list[str]] = []
    sessions_started = False

    def run_command(command: list[str]) -> None:
        commands.append(command)

    def session_factory(request):
        nonlocal sessions_started
        sessions_started = True
        raise AssertionError("must not start a session")

    with pytest.raises(ValueError, match="worktree revision"):
        run_counterbalanced_forward_pilot(
            task,
            persisted_brief=brief,
            repository=Path("repository"),
            worktree_root=Path("worktrees"),
            resolve_persisted_brief=lambda forward_task, artifact_id: brief,
            session_factory=session_factory,
            run_command=run_command,
            resolve_worktree_revision=lambda worktree: "different-sha",
            observe_changed_paths=lambda worktree, base_revision: ("src/chips/evaluation/forward.py",),
        )

    assert sessions_started is False
    assert commands[0][3:5] == ["worktree", "add"]
    assert commands[-1][3:5] == ["worktree", "remove"]


def test_matching_worktree_revision_keeps_four_arm_execution() -> None:
    task = _task()
    brief = _brief(task)
    started: list[str] = []

    def session_factory(request):
        index = len(started) + 1
        return ForwardArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            run=lambda agent_input: (
                started.append(request.arm) or AgentExecution(1, 1.0, True)
            ),
            verify=lambda worktree, changed_paths: _evidence(),
            close=lambda: None,
        )

    _run(
        task,
        brief,
        session_factory=session_factory,
        worktree_revision_resolver=lambda worktree: task.base_revision,
    )

    assert started == ["baseline", "chips", "chips", "baseline"]
