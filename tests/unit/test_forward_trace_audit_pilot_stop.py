"""The trace-audit pilot does not dispatch another arm after bad evidence."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from chips.evaluation.execution import AgentExecution
from chips.evaluation import forward_fail_fast as fail_fast
from chips.evaluation.forward_execution import ForwardArmSession


def _wrapped_session(monkeypatch, execution: AgentExecution, *, accepted: bool = True):
    verified: list[bool] = []
    base = ForwardArmSession(
        session_id="session-1",
        evidence_store_id="store-1",
        run=lambda _agent_input: execution,
        verify=lambda _worktree, _paths: (
            verified.append(True)
            or SimpleNamespace(is_accepted_for=lambda _task: accepted)
        ),
        close=lambda: None,
    )
    monkeypatch.setattr(fail_fast, "make_evaluator_session_factory", lambda **_kwargs: lambda _request: base)
    request = SimpleNamespace(arm="baseline", task=object())
    return fail_fast.make_fail_fast_session_factory()(request), verified


def test_incomplete_arm_stops_before_verification(monkeypatch) -> None:
    session, verified = _wrapped_session(
        monkeypatch,
        AgentExecution(
            tool_calls=None,
            elapsed_seconds=120,
            completed=False,
            trace_artifact_id="trace:timeout",
        ),
    )
    with pytest.raises(fail_fast.ForwardPilotEarlyStop) as error:
        session.run(object())
    assert error.value.payload["reason"] == "incomplete_turn"
    assert error.value.payload["trace_artifact_id"] == "trace:timeout"
    assert verified == []


def test_missing_usage_stops_before_verification(monkeypatch) -> None:
    session, verified = _wrapped_session(
        monkeypatch,
        AgentExecution(tool_calls=1, elapsed_seconds=2, completed=True),
    )
    with pytest.raises(fail_fast.ForwardPilotEarlyStop) as error:
        session.run(object())
    assert error.value.payload["reason"] == "missing_usage"
    assert verified == []


def test_rejected_verification_stops_after_valid_usage(monkeypatch) -> None:
    execution = AgentExecution(
        tool_calls=1,
        elapsed_seconds=2,
        completed=True,
        input_tokens=100,
        cached_tokens=20,
        output_tokens=4,
    )
    session, verified = _wrapped_session(monkeypatch, execution, accepted=False)
    assert session.run(object()) is execution
    with pytest.raises(fail_fast.ForwardPilotEarlyStop) as error:
        session.verify("worktree", ("some-file.py",))
    assert error.value.payload["reason"] == "verification_rejected"
    assert verified == [True]


def test_bounded_process_returns_successful_stdout(tmp_path) -> None:
    output = fail_fast.run_bounded_process(
        [sys.executable, "-c", "print('ready')"],
        "prompt",
        tmp_path,
        timeout_seconds=2,
    )
    assert output.returncode == 0
    assert output.stdout.strip() == "ready"


def test_bounded_process_reports_timeout(tmp_path) -> None:
    output = fail_fast.run_bounded_process(
        [sys.executable, "-c", "import time; time.sleep(5)"],
        "prompt",
        tmp_path,
        timeout_seconds=0.05,
    )
    assert output.returncode == 124
