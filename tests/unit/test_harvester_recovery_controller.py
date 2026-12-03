from __future__ import annotations

from typing import NoReturn, get_type_hints
from datetime import datetime, timedelta, timezone
from inspect import signature
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from chips.harvester.recovery import RecoveryPolicy
from chips.harvester.recovery_controller import HarvesterRecoveryController
from chips.harvester.status_repository import HarvesterRunStatus


def _failed_status(*, failures: int, last_failed_at: datetime) -> HarvesterRunStatus:
    return HarvesterRunStatus(
        last_started_at=last_failed_at - timedelta(seconds=1),
        last_finished_at=last_failed_at,
        last_succeeded_at=None,
        last_failed_at=last_failed_at,
        consecutive_failures=failures,
        last_error="embedder unavailable",
        last_run_result="failed",
        poll_interval_seconds=60,
        updated_at=last_failed_at,
    )


def _blocked_status(*, last_failed_at: datetime) -> HarvesterRunStatus:
    return HarvesterRunStatus(
        last_started_at=last_failed_at - timedelta(seconds=1),
        last_finished_at=last_failed_at,
        last_succeeded_at=None,
        last_failed_at=last_failed_at,
        consecutive_failures=3,
        last_error="failure_budget_exhausted",
        last_run_result="blocked",
        poll_interval_seconds=60,
        updated_at=last_failed_at,
    )


def _active_status(
    *,
    state: str,
    run_id: UUID,
    last_heartbeat_at: datetime | None,
) -> HarvesterRunStatus:
    return HarvesterRunStatus(
        last_started_at=last_heartbeat_at,
        last_finished_at=None,
        last_succeeded_at=None,
        last_failed_at=None,
        consecutive_failures=0,
        last_error=None,
        last_run_result=state,
        poll_interval_seconds=60,
        updated_at=last_heartbeat_at,
        active_run_id=run_id,
        last_heartbeat_at=last_heartbeat_at,
    )


def test_replay_daemon_protocol_declares_controller_finalize_status_argument():
    from chips.harvester.recovery_controller import ReplayDaemon

    assert "finalize_status" in signature(ReplayDaemon.replay_range).parameters


@pytest.mark.parametrize("lease_timeout", [0.0, float("inf")])
def test_controller_rejects_nonpositive_or_nonfinite_active_lease_timeout(lease_timeout):
    with pytest.raises(ValueError, match="positive finite"):
        HarvesterRecoveryController(
            status_repository=MagicMock(),
            checkpoint_repository=MagicMock(),
            daemon=MagicMock(),
            active_lease_timeout_seconds=lease_timeout,
        )


def test_block_owned_lease_is_a_terminal_fence() -> None:
    """Callers must not continue after the fenced failure path returns."""
    hints = get_type_hints(HarvesterRecoveryController._block_owned_lease)

    assert hints["return"] is NoReturn


def test_controller_fences_expired_active_lease_before_any_replay():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    run_id = UUID("11111111-2222-3333-4444-555555555555")
    status_repo = MagicMock()
    status_repo.get.return_value = _active_status(
        state="running",
        run_id=run_id,
        last_heartbeat_at=now - timedelta(seconds=301),
    )
    status_repo.fence_stale_active_lease.return_value = True
    checkpoint_repo = MagicMock()
    daemon = MagicMock()

    result = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        active_lease_timeout_seconds=300,
    ).recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    assert result.action == "manual_repair"
    assert result.reason == "stale_active_lease_fenced"
    status_repo.fence_stale_active_lease.assert_called_once_with(
        "active lease heartbeat expired",
        run_id,
        stale_before=now - timedelta(seconds=300),
        poll_interval_seconds=60,
    )
    checkpoint_repo.record_started.assert_not_called()
    daemon.replay_range.assert_not_called()


def test_controller_fences_active_lease_without_a_heartbeat():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    run_id = UUID("11111111-2222-3333-4444-555555555557")
    status_repo = MagicMock()
    status_repo.get.return_value = _active_status(
        state="replaying",
        run_id=run_id,
        last_heartbeat_at=None,
    )
    status_repo.fence_stale_active_lease.return_value = True
    checkpoint_repo = MagicMock()
    daemon = MagicMock()

    result = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
    ).recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    assert result.action == "manual_repair"
    status_repo.fence_stale_active_lease.assert_called_once()
    daemon.replay_range.assert_not_called()


def test_controller_refuses_replay_when_a_stale_lease_fence_loses_the_race():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _active_status(
        state="running",
        run_id=UUID("11111111-2222-3333-4444-555555555558"),
        last_heartbeat_at=now - timedelta(seconds=301),
    )
    status_repo.fence_stale_active_lease.return_value = False
    checkpoint_repo = MagicMock()
    daemon = MagicMock()

    with pytest.raises(RuntimeError, match="stale lease could be fenced"):
        HarvesterRecoveryController(
            status_repository=status_repo,
            checkpoint_repository=checkpoint_repo,
            daemon=daemon,
        ).recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    checkpoint_repo.record_started.assert_not_called()
    daemon.replay_range.assert_not_called()


def test_controller_preserves_a_fresh_active_lease():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _active_status(
        state="replaying",
        run_id=UUID("11111111-2222-3333-4444-555555555556"),
        last_heartbeat_at=now - timedelta(seconds=299),
    )
    checkpoint_repo = MagicMock()
    daemon = MagicMock()

    result = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        active_lease_timeout_seconds=300,
    ).recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    assert result.action == "wait"
    assert result.reason == "run_already_active"
    status_repo.fence_stale_active_lease.assert_not_called()
    checkpoint_repo.record_started.assert_not_called()
    daemon.replay_range.assert_not_called()


def test_controller_replays_only_an_explicit_range_after_backoff():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(
        failures=1,
        last_failed_at=now - timedelta(seconds=10),
    )
    run_id = UUID("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")
    status_repo.mark_replaying.return_value = run_id
    checkpoint_repo = MagicMock()
    daemon = MagicMock()
    daemon.replay_range.return_value = 7
    request = ReplayRequest("base-sha", "target-sha", 25)

    result = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=5),
    ).recover(request, now=now)

    assert result.action == "replay"
    assert result.replayed_count == 7
    status_repo.mark_replaying.assert_called_once_with(poll_interval_seconds=60)
    checkpoint_repo.record_started.assert_called_once_with(
        run_id, request, attempt_number=1
    )
    daemon.replay_range.assert_called_once_with(
        start_exclusive_sha="base-sha",
        end_inclusive_sha="target-sha",
        limit=25,
        run_id=run_id,
        finalize_status=False,
    )
    checkpoint_repo.mark_succeeded.assert_not_called()
    status_repo.finalize_replay.assert_called_once_with(
        run_id, poll_interval_seconds=60
    )


def test_controller_blocks_when_failure_budget_is_exhausted():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(failures=3, last_failed_at=now)
    status_repo.block_failed.return_value = True
    daemon = MagicMock()
    checkpoint_repo = MagicMock()

    result = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(max_consecutive_failures=3),
    ).recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    assert result.action == "block"
    assert result.replayed_count is None
    status_repo.block_failed.assert_called_once_with(
        "failure_budget_exhausted", poll_interval_seconds=60
    )
    daemon.replay_range.assert_not_called()
    checkpoint_repo.record_started.assert_not_called()


def test_controller_does_not_create_a_replay_for_a_backoff_wait():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(
        failures=2,
        last_failed_at=now - timedelta(seconds=1),
    )
    checkpoint_repo = MagicMock()
    daemon = MagicMock()

    result = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=10),
    ).recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    assert result.action == "wait"
    assert result.replayed_count is None
    status_repo.mark_replaying.assert_not_called()
    checkpoint_repo.record_started.assert_not_called()
    daemon.replay_range.assert_not_called()


def test_controller_blocks_the_owned_lease_when_checkpoint_persistence_fails():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(
        failures=1,
        last_failed_at=now - timedelta(seconds=10),
    )
    run_id = UUID("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")
    status_repo.mark_replaying.return_value = run_id
    status_repo.mark_blocked.return_value = True
    checkpoint_repo = MagicMock()
    checkpoint_repo.record_started.side_effect = RuntimeError("database unavailable")
    daemon = MagicMock()

    controller = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=5),
    )

    with pytest.raises(RuntimeError, match="replay checkpoint persistence failed"):
        controller.recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    status_repo.mark_blocked.assert_called_once_with(
        "replay checkpoint persistence failed: database unavailable",
        run_id,
        poll_interval_seconds=60,
    )
    checkpoint_repo.mark_failed.assert_not_called()
    daemon.replay_range.assert_not_called()


def test_controller_blocks_the_owned_lease_when_replay_execution_fails():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(
        failures=1,
        last_failed_at=now - timedelta(seconds=10),
    )
    run_id = UUID("abababab-abab-abab-abab-abababababab")
    status_repo.mark_replaying.return_value = run_id
    status_repo.mark_blocked.return_value = True
    checkpoint_repo = MagicMock()
    daemon = MagicMock()
    daemon.replay_range.side_effect = RuntimeError("embedder timed out")

    controller = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=5),
    )

    with pytest.raises(RuntimeError, match="replay execution failed"):
        controller.recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    checkpoint_repo.mark_failed.assert_called_once_with(run_id, "embedder timed out")
    status_repo.mark_blocked.assert_called_once_with(
        "replay execution failed: embedder timed out",
        run_id,
        poll_interval_seconds=60,
    )


def test_controller_blocks_replay_lease_when_failure_checkpoint_cannot_be_written():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(
        failures=1,
        last_failed_at=now - timedelta(seconds=10),
    )
    run_id = UUID("cdcdcdcd-cdcd-cdcd-cdcd-cdcdcdcdcdcd")
    status_repo.mark_replaying.return_value = run_id
    status_repo.mark_blocked.return_value = True
    checkpoint_repo = MagicMock()
    checkpoint_repo.mark_failed.side_effect = RuntimeError("checkpoint database unavailable")
    daemon = MagicMock()
    daemon.replay_range.side_effect = RuntimeError("embedder timed out")

    controller = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=5),
    )

    with pytest.raises(RuntimeError, match="checkpoint failure could not be recorded"):
        controller.recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    status_repo.mark_blocked.assert_called_once_with(
        "replay execution failed and checkpoint failure could not be recorded: "
        "checkpoint database unavailable",
        run_id,
        poll_interval_seconds=60,
    )


def test_controller_blocks_owned_lease_when_status_finalization_raises():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(
        failures=1,
        last_failed_at=now - timedelta(seconds=10),
    )
    run_id = UUID("dededede-dede-dede-dede-dededededede")
    status_repo.mark_replaying.return_value = run_id
    status_repo.finalize_replay.side_effect = RuntimeError("status database unavailable")
    status_repo.mark_blocked.return_value = True
    checkpoint_repo = MagicMock()
    daemon = MagicMock()
    daemon.replay_range.return_value = 4

    controller = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=5),
    )

    with pytest.raises(RuntimeError, match="replay status finalization failed"):
        controller.recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    checkpoint_repo.mark_succeeded.assert_not_called()
    checkpoint_repo.mark_failed.assert_not_called()
    status_repo.mark_blocked.assert_called_once_with(
        "replay status finalization failed: status database unavailable",
        run_id,
        poll_interval_seconds=60,
    )


def test_controller_does_not_block_when_replay_finalization_loses_lease():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(
        failures=1,
        last_failed_at=now - timedelta(seconds=10),
    )
    status_repo.mark_replaying.return_value = UUID("efefefef-efef-efef-efef-efefefefefef")
    status_repo.finalize_replay.return_value = False
    checkpoint_repo = MagicMock()
    daemon = MagicMock()
    daemon.replay_range.return_value = 4

    controller = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=5),
    )

    with pytest.raises(RuntimeError, match="state changed before replay could be finalized"):
        controller.recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    checkpoint_repo.mark_failed.assert_not_called()
    status_repo.mark_blocked.assert_not_called()


def test_controller_requires_explicit_operator_resume_for_a_blocked_replay():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _blocked_status(last_failed_at=now)
    run_id = UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")
    status_repo.resume_blocked.return_value = run_id
    checkpoint_repo = MagicMock()
    daemon = MagicMock()
    daemon.replay_range.return_value = 4
    request = ReplayRequest("base-sha", "target-sha", 25)

    result = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
    ).resume_blocked(request)

    assert result.action == "replay"
    assert result.reason == "operator_resumed_blocked_replay"
    assert result.replayed_count == 4
    status_repo.resume_blocked.assert_called_once_with(poll_interval_seconds=60)
    checkpoint_repo.record_started.assert_called_once_with(
        run_id, request, attempt_number=1
    )
    checkpoint_repo.mark_succeeded.assert_not_called()
    status_repo.finalize_replay.assert_called_once_with(
        run_id, poll_interval_seconds=60
    )


def test_controller_blocks_the_owned_lease_when_atomic_finalization_fails():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(
        failures=1,
        last_failed_at=now - timedelta(seconds=10),
    )
    run_id = UUID("abababab-abab-abab-abab-abababababab")
    status_repo.mark_replaying.return_value = run_id
    status_repo.mark_blocked.return_value = True
    checkpoint_repo = MagicMock()
    status_repo.finalize_replay.side_effect = RuntimeError("checkpoint write lost")
    daemon = MagicMock()
    daemon.replay_range.return_value = 4

    controller = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=5),
    )

    with pytest.raises(RuntimeError, match="checkpoint write lost"):
        controller.recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    daemon.replay_range.assert_called_once_with(
        start_exclusive_sha="base-sha",
        end_inclusive_sha="target-sha",
        limit=25,
        run_id=run_id,
        finalize_status=False,
    )
    checkpoint_repo.mark_succeeded.assert_not_called()
    checkpoint_repo.mark_failed.assert_not_called()
    status_repo.mark_blocked.assert_called_once_with(
        "replay status finalization failed: checkpoint write lost",
        run_id,
        poll_interval_seconds=60,
    )


def test_controller_never_uses_separate_checkpoint_terminal_writes():
    from chips.harvester.recovery_controller import (
        HarvesterRecoveryController,
        ReplayRequest,
    )

    now = datetime(2026, 9, 8, 12, 0, tzinfo=timezone.utc)
    status_repo = MagicMock()
    status_repo.get.return_value = _failed_status(
        failures=1,
        last_failed_at=now - timedelta(seconds=10),
    )
    run_id = UUID("cdcdcdcd-cdcd-cdcd-cdcd-cdcdcdcdcdcd")
    status_repo.mark_replaying.return_value = run_id
    status_repo.mark_blocked.return_value = True
    checkpoint_repo = MagicMock()
    status_repo.finalize_replay.side_effect = RuntimeError("checkpoint write lost")
    daemon = MagicMock()
    daemon.replay_range.return_value = 4

    controller = HarvesterRecoveryController(
        status_repository=status_repo,
        checkpoint_repository=checkpoint_repo,
        daemon=daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=5),
    )

    with pytest.raises(RuntimeError, match="replay status finalization failed"):
        controller.recover(ReplayRequest("base-sha", "target-sha", 25), now=now)

    checkpoint_repo.mark_succeeded.assert_not_called()
    checkpoint_repo.mark_failed.assert_not_called()
    status_repo.mark_blocked.assert_called_once_with(
        "replay status finalization failed: checkpoint write lost",
        run_id,
        poll_interval_seconds=60,
    )
