"""Pure replay-recovery decisions for the harvester lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


RecoveryAction = Literal["none", "replay", "wait", "block", "manual_repair"]


@dataclass(frozen=True)
class ReplayRequest:
    """An operator-approved immutable Git range for one recovery attempt."""

    start_exclusive_sha: str
    end_inclusive_sha: str
    limit: int

    def __post_init__(self) -> None:
        if not self.start_exclusive_sha.strip() or not self.end_inclusive_sha.strip():
            raise ValueError("replay range SHA values must not be empty")
        if self.limit < 1:
            raise ValueError("replay range limit must be at least one")


@dataclass(frozen=True)
class RecoveryPolicy:
    """The bounded automatic-recovery policy; execution stays elsewhere."""

    max_consecutive_failures: int = 3
    initial_backoff_seconds: float = 5.0
    max_backoff_seconds: float = 5 * 60

    def __post_init__(self) -> None:
        if self.max_consecutive_failures < 1:
            raise ValueError("max_consecutive_failures must be at least one")
        if self.initial_backoff_seconds <= 0:
            raise ValueError("initial_backoff_seconds must be positive")
        if self.max_backoff_seconds < self.initial_backoff_seconds:
            raise ValueError("max_backoff_seconds must cover the initial delay")


@dataclass(frozen=True)
class RecoveryDecision:
    """An auditable recovery action chosen from persisted lifecycle evidence."""

    action: RecoveryAction
    reason: str
    retry_after_seconds: float | None = None


def decide_recovery(
    *,
    last_run_result: str | None,
    consecutive_failures: int,
    last_failed_at: datetime | None = None,
    now: datetime | None = None,
    policy: RecoveryPolicy = RecoveryPolicy(),
) -> RecoveryDecision:
    """Choose a bounded action without performing I/O or mutating run state."""

    if consecutive_failures < 0:
        raise ValueError("consecutive_failures cannot be negative")
    if last_run_result not in {
        None,
        "running",
        "replaying",
        "blocked",
        "succeeded",
        "failed",
    }:
        raise ValueError(f"unknown last_run_result: {last_run_result}")

    if last_run_result == "blocked":
        return RecoveryDecision("manual_repair", "operator_reset_required")
    if last_run_result in {"running", "replaying"}:
        return RecoveryDecision("wait", "run_already_active")
    if last_run_result == "failed":
        if consecutive_failures >= policy.max_consecutive_failures:
            return RecoveryDecision("block", "failure_budget_exhausted")
        if last_failed_at is None:
            return RecoveryDecision("block", "failure_timestamp_missing")
        if last_failed_at is not None and now is not None:
            delay_seconds = min(
                policy.initial_backoff_seconds * (2 ** (consecutive_failures - 1)),
                policy.max_backoff_seconds,
            )
            elapsed_seconds = max((now - last_failed_at).total_seconds(), 0.0)
            if elapsed_seconds < delay_seconds:
                return RecoveryDecision(
                    "wait",
                    "retry_backoff_active",
                    retry_after_seconds=delay_seconds - elapsed_seconds,
                )
        return RecoveryDecision("replay", "failure_budget_remaining")
    return RecoveryDecision("none", "no_recovery_required")
