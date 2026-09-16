from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from chips.harvester.recovery import RecoveryPolicy, decide_recovery


def test_failed_run_replays_while_within_the_failure_budget() -> None:
    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    decision = decide_recovery(
        last_run_result="failed",
        consecutive_failures=2,
        last_failed_at=now - timedelta(seconds=60),
        now=now,
        policy=RecoveryPolicy(max_consecutive_failures=3),
    )

    assert decision.action == "replay"
    assert decision.reason == "failure_budget_remaining"


def test_failed_run_blocks_when_the_failure_budget_is_exhausted() -> None:
    decision = decide_recovery(
        last_run_result="failed",
        consecutive_failures=3,
        policy=RecoveryPolicy(max_consecutive_failures=3),
    )

    assert decision.action == "block"
    assert decision.reason == "failure_budget_exhausted"


@pytest.mark.parametrize("last_run_result", ["running", "replaying"])
def test_active_harvester_run_is_not_started_twice(last_run_result: str) -> None:
    decision = decide_recovery(
        last_run_result=last_run_result,
        consecutive_failures=0,
    )

    assert decision.action == "wait"
    assert decision.reason == "run_already_active"


def test_blocked_harvester_requires_manual_repair() -> None:
    decision = decide_recovery(
        last_run_result="blocked",
        consecutive_failures=3,
    )

    assert decision.action == "manual_repair"
    assert decision.reason == "operator_reset_required"


@pytest.mark.parametrize("last_run_result", [None, "succeeded"])
def test_healthy_or_unknown_history_does_not_request_replay(last_run_result: str | None) -> None:
    decision = decide_recovery(
        last_run_result=last_run_result,
        consecutive_failures=0,
    )

    assert decision.action == "none"


def test_negative_failure_count_is_rejected() -> None:
    with pytest.raises(ValueError, match="consecutive_failures"):
        decide_recovery(last_run_result="failed", consecutive_failures=-1)


def test_invalid_failure_budget_is_rejected() -> None:
    with pytest.raises(ValueError, match="max_consecutive_failures"):
        RecoveryPolicy(max_consecutive_failures=0)


def test_unknown_persisted_run_state_fails_closed() -> None:
    with pytest.raises(ValueError, match="last_run_result"):
        decide_recovery(last_run_result="unexpected", consecutive_failures=0)


def test_failed_run_waits_until_exponential_backoff_expires() -> None:
    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    decision = decide_recovery(
        last_run_result="failed",
        consecutive_failures=2,
        last_failed_at=now - timedelta(seconds=15),
        now=now,
        policy=RecoveryPolicy(
            max_consecutive_failures=3,
            initial_backoff_seconds=10,
            max_backoff_seconds=60,
        ),
    )

    assert decision.action == "wait"
    assert decision.reason == "retry_backoff_active"
    assert decision.retry_after_seconds == 5.0


def test_failed_run_without_failure_timestamp_blocks_for_operator_repair() -> None:
    decision = decide_recovery(
        last_run_result="failed",
        consecutive_failures=1,
        last_failed_at=None,
        now=datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc),
    )

    assert decision.action == "block"
    assert decision.reason == "failure_timestamp_missing"


def test_failed_run_replays_after_exponential_backoff_expires() -> None:
    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    decision = decide_recovery(
        last_run_result="failed",
        consecutive_failures=2,
        last_failed_at=now - timedelta(seconds=20),
        now=now,
        policy=RecoveryPolicy(
            max_consecutive_failures=3,
            initial_backoff_seconds=10,
            max_backoff_seconds=60,
        ),
    )

    assert decision.action == "replay"
    assert decision.retry_after_seconds is None
