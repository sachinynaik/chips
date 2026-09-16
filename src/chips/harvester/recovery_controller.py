"""Bounded execution of the pure harvester recovery policy."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import NoReturn, Protocol
from uuid import UUID

from chips.harvester.recovery import (
    RecoveryDecision,
    RecoveryPolicy,
    ReplayRequest,
    decide_recovery,
)
from chips.harvester.lease import (
    DEFAULT_ACTIVE_LEASE_TIMEOUT_SECONDS,
    validate_active_lease_timeout,
)
from chips.harvester.status_repository import HarvesterRunStatus


@dataclass(frozen=True)
class RecoveryExecution:
    action: str
    reason: str
    replayed_count: int | None = None


class RecoveryStatusRepository(Protocol):
    def get(self) -> HarvesterRunStatus | None: ...

    def mark_replaying(self, *, poll_interval_seconds: int | None = None) -> UUID: ...

    def resume_blocked(self, *, poll_interval_seconds: int | None = None) -> UUID: ...

    def block_failed(
        self, error: str, *, poll_interval_seconds: int | None = None
    ) -> bool: ...

    def mark_blocked(
        self,
        error: str,
        run_id: UUID,
        *,
        poll_interval_seconds: int | None = None,
    ) -> bool: ...

    def fence_stale_active_lease(
        self,
        error: str,
        run_id: UUID,
        *,
        stale_before: datetime,
        poll_interval_seconds: int | None = None,
    ) -> bool: ...

    def finalize_replay(
        self, run_id: UUID, *, poll_interval_seconds: int | None = None
    ) -> bool: ...


class ReplayCheckpointWriter(Protocol):
    def record_started(
        self,
        run_id: UUID,
        request: ReplayRequest,
        *,
        attempt_number: int,
    ) -> None: ...

    def mark_succeeded(self, run_id: UUID) -> None: ...

    def mark_failed(self, run_id: UUID, error: str) -> None: ...


class ReplayDaemon(Protocol):
    def replay_range(
        self,
        *,
        start_exclusive_sha: str,
        end_inclusive_sha: str,
        limit: int,
        run_id: UUID,
        finalize_status: bool = True,
    ) -> int: ...


class HarvesterRecoveryController:
    """Apply one bounded recovery decision without creating implicit ranges."""

    def __init__(
        self,
        *,
        status_repository: RecoveryStatusRepository,
        checkpoint_repository: ReplayCheckpointWriter,
        daemon: ReplayDaemon,
        policy: RecoveryPolicy = RecoveryPolicy(),
        active_lease_timeout_seconds: float = DEFAULT_ACTIVE_LEASE_TIMEOUT_SECONDS,
    ) -> None:
        active_lease_timeout_seconds = validate_active_lease_timeout(
            active_lease_timeout_seconds
        )
        self._status_repository = status_repository
        self._checkpoint_repository = checkpoint_repository
        self._daemon = daemon
        self._policy = policy
        self._active_lease_timeout_seconds = active_lease_timeout_seconds

    def recover(self, request: ReplayRequest, *, now: datetime) -> RecoveryExecution:
        status = self._status_repository.get()
        if self._is_stale_active_lease(status, now=now):
            assert status is not None
            if status.active_run_id is None:
                raise RuntimeError("stale active harvester state lacks an active_run_id")
            stale_before = now - timedelta(
                seconds=self._active_lease_timeout_seconds
            )
            if not self._status_repository.fence_stale_active_lease(
                "active lease heartbeat expired",
                status.active_run_id,
                stale_before=stale_before,
                poll_interval_seconds=status.poll_interval_seconds,
            ):
                raise RuntimeError("harvester state changed before stale lease could be fenced")
            return RecoveryExecution("manual_repair", "stale_active_lease_fenced")
        decision = decide_recovery(
            last_run_result=status.last_run_result if status else None,
            consecutive_failures=status.consecutive_failures if status else 0,
            last_failed_at=status.last_failed_at if status else None,
            now=now,
            policy=self._policy,
        )
        poll_interval_seconds = status.poll_interval_seconds if status else None
        if decision.action == "block":
            if not self._status_repository.block_failed(
                decision.reason,
                poll_interval_seconds=poll_interval_seconds,
            ):
                raise RuntimeError("harvester state changed before it could be blocked")
            return _execution(decision)
        if decision.action != "replay":
            return _execution(decision)

        run_id = self._status_repository.mark_replaying(
            poll_interval_seconds=poll_interval_seconds,
        )
        return self._execute_replay(
            run_id=run_id,
            request=request,
            attempt_number=max(1, status.consecutive_failures if status else 0),
            reason=decision.reason,
            poll_interval_seconds=poll_interval_seconds,
        )

    def _is_stale_active_lease(
        self, status: HarvesterRunStatus | None, *, now: datetime
    ) -> bool:
        if status is None or status.last_run_result not in {"running", "replaying"}:
            return False
        if status.last_heartbeat_at is None:
            return True
        return (
            now - status.last_heartbeat_at
        ).total_seconds() >= self._active_lease_timeout_seconds

    def resume_blocked(self, request: ReplayRequest) -> RecoveryExecution:
        """Execute an operator-approved replay after a blocked failure budget."""

        status = self._status_repository.get()
        if status is None or status.last_run_result != "blocked":
            raise RuntimeError("only a blocked harvester run can be manually resumed")

        run_id = self._status_repository.resume_blocked(
            poll_interval_seconds=status.poll_interval_seconds,
        )
        return self._execute_replay(
            run_id=run_id,
            request=request,
            attempt_number=1,
            reason="operator_resumed_blocked_replay",
            poll_interval_seconds=status.poll_interval_seconds,
        )

    def _execute_replay(
        self,
        *,
        run_id: UUID,
        request: ReplayRequest,
        attempt_number: int,
        reason: str,
        poll_interval_seconds: int | None,
    ) -> RecoveryExecution:
        checkpoint_started = False
        try:
            self._checkpoint_repository.record_started(
                run_id,
                request,
                attempt_number=attempt_number,
            )
            checkpoint_started = True
            replayed_count = self._daemon.replay_range(
                start_exclusive_sha=request.start_exclusive_sha,
                end_inclusive_sha=request.end_inclusive_sha,
                limit=request.limit,
                run_id=run_id,
                finalize_status=False,
            )
        except Exception as exc:
            if not checkpoint_started:
                self._block_owned_lease(
                    run_id=run_id,
                    error=f"replay checkpoint persistence failed: {exc}",
                    poll_interval_seconds=poll_interval_seconds,
                    cause=exc,
                )
            try:
                self._checkpoint_repository.mark_failed(run_id, str(exc))
            except Exception as checkpoint_error:
                self._block_owned_lease(
                    run_id=run_id,
                    error=(
                        "replay execution failed and checkpoint failure could not "
                        f"be recorded: {checkpoint_error}"
                    ),
                    poll_interval_seconds=poll_interval_seconds,
                    cause=exc,
                )
            self._block_owned_lease(
                run_id=run_id,
                error=f"replay execution failed: {exc}",
                poll_interval_seconds=poll_interval_seconds,
                cause=exc,
            )
        try:
            finalized = self._status_repository.finalize_replay(
                run_id,
                poll_interval_seconds=poll_interval_seconds,
            )
        except Exception as exc:
            error = f"replay status finalization failed: {exc}"
            self._block_owned_lease(
                run_id=run_id,
                error=error,
                poll_interval_seconds=poll_interval_seconds,
                cause=exc,
            )
        if not finalized:
            raise RuntimeError("harvester state changed before replay could be finalized")
        return RecoveryExecution(
            action="replay",
            reason=reason,
            replayed_count=replayed_count,
        )

    def _block_owned_lease(
        self,
        *,
        run_id: UUID,
        error: str,
        poll_interval_seconds: int | None,
        cause: Exception,
    ) -> NoReturn:
        if not self._status_repository.mark_blocked(
            error,
            run_id,
            poll_interval_seconds=poll_interval_seconds,
        ):
            raise RuntimeError(
                "harvester replay lease could not be blocked after checkpoint failure"
            ) from cause
        raise RuntimeError(error) from cause


def _execution(decision: RecoveryDecision) -> RecoveryExecution:
    return RecoveryExecution(action=decision.action, reason=decision.reason)
