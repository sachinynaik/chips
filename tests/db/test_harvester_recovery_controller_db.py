from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from git import Repo

from chips.harvester.git_reader import GitReader
from chips.harvester.recovery import RecoveryPolicy, ReplayRequest
from chips.harvester.recovery_controller import HarvesterRecoveryController
from chips.harvester.replay_checkpoint_repository import ReplayCheckpointRepository
from chips.harvester.status_repository import HarvesterStatusRepository


class _InterruptedReplayDaemon:
    def replay_range(
        self,
        *,
        start_exclusive_sha: str,
        end_inclusive_sha: str,
        limit: int,
        run_id: UUID,
        finalize_status: bool = True,
    ) -> int:
        raise OSError("simulated replay transport interruption")


class _MalformedRangeReplayDaemon:
    def replay_range(
        self,
        *,
        start_exclusive_sha: str,
        end_inclusive_sha: str,
        limit: int,
        run_id: UUID,
        finalize_status: bool = True,
    ) -> int:
        raise ValueError("malformed replay cursor: unknown revision")


class _GitReaderReplayDaemon:
    """Use the production range reader so Git rejects an actual bad revision."""

    def __init__(self, repository_path: str) -> None:
        self._reader = GitReader(repository_path)

    def replay_range(
        self,
        *,
        start_exclusive_sha: str,
        end_inclusive_sha: str,
        limit: int,
        run_id: UUID,
        finalize_status: bool = True,
    ) -> int:
        return len(
            self._reader.commits_between(
                start_exclusive_sha=start_exclusive_sha,
                end_inclusive_sha=end_inclusive_sha,
                limit=limit,
            )
        )


class _UnexpectedReplayDaemon:
    def replay_range(
        self,
        *,
        start_exclusive_sha: str,
        end_inclusive_sha: str,
        limit: int,
        run_id: UUID,
        finalize_status: bool = True,
    ) -> int:
        raise AssertionError("a stale active lease must be fenced before replay")


class _SuccessfulReplayDaemon:
    def __init__(self) -> None:
        self.called_with: tuple[str, str, int, UUID, bool] | None = None

    def replay_range(
        self,
        *,
        start_exclusive_sha: str,
        end_inclusive_sha: str,
        limit: int,
        run_id: UUID,
        finalize_status: bool = True,
    ) -> int:
        self.called_with = (
            start_exclusive_sha,
            end_inclusive_sha,
            limit,
            run_id,
            finalize_status,
        )
        return 3


class _FinalizationFailingStatusRepository(HarvesterStatusRepository):
    def finalize_replay(
        self,
        run_id: UUID,
        *,
        poll_interval_seconds: int | None = None,
    ) -> bool:
        raise RuntimeError("simulated replay finalization failure")


class _MarkFailedFailingCheckpointRepository(ReplayCheckpointRepository):
    def mark_failed(self, run_id: UUID, error: str) -> None:
        raise RuntimeError("simulated checkpoint terminal-write failure")


def _clear_recovery_rows(conn) -> None:
    conn.execute("TRUNCATE cortex_harvester_replay_checkpoints")
    conn.execute("TRUNCATE cortex_harvester_status")
    conn.commit()


def test_replay_execution_interruption_blocks_owner_and_checkpoint(conn) -> None:
    """A persisted replay interruption cannot leave an active lease behind."""
    _clear_recovery_rows(conn)
    status_repository = HarvesterStatusRepository(conn)
    failed_run_id = status_repository.mark_started(poll_interval_seconds=60)
    assert status_repository.mark_failed(
        "initial harvest interruption", failed_run_id, poll_interval_seconds=60
    )
    failed_status = status_repository.get()
    assert failed_status is not None
    assert failed_status.last_failed_at is not None

    controller = HarvesterRecoveryController(
        status_repository=status_repository,
        checkpoint_repository=ReplayCheckpointRepository(conn),
        daemon=_InterruptedReplayDaemon(),
        policy=RecoveryPolicy(initial_backoff_seconds=1),
    )
    request = ReplayRequest("a" * 40, "b" * 40, 25)

    with pytest.raises(
        RuntimeError,
        match="replay execution failed: simulated replay transport interruption",
    ) as raised:
        controller.recover(
            request,
            now=failed_status.last_failed_at + timedelta(seconds=2),
        )
    assert isinstance(raised.value.__cause__, OSError)

    status = status_repository.get()
    assert status is not None
    assert status.last_run_result == "blocked"
    assert status.active_run_id is None
    assert status.last_error == (
        "replay execution failed: simulated replay transport interruption"
    )

    checkpoint = conn.execute(
        """
        SELECT status, failure_reason, remediation
        FROM cortex_harvester_replay_checkpoints
        """
    ).fetchone()
    assert checkpoint == (
        "failed",
        "simulated replay transport interruption",
        "manual_resume_required",
    )


def test_malformed_replay_cursor_blocks_owner_and_preserves_remediation(conn) -> None:
    """A Git range rejection becomes a durable manual-resume condition."""
    _clear_recovery_rows(conn)
    status_repository = HarvesterStatusRepository(conn)
    failed_run_id = status_repository.mark_started(poll_interval_seconds=60)
    assert status_repository.mark_failed(
        "initial harvest interruption", failed_run_id, poll_interval_seconds=60
    )
    failed_status = status_repository.get()
    assert failed_status is not None
    assert failed_status.last_failed_at is not None

    controller = HarvesterRecoveryController(
        status_repository=status_repository,
        checkpoint_repository=ReplayCheckpointRepository(conn),
        daemon=_MalformedRangeReplayDaemon(),
        policy=RecoveryPolicy(initial_backoff_seconds=1),
    )

    with pytest.raises(
        RuntimeError,
        match="replay execution failed: malformed replay cursor: unknown revision",
    ) as raised:
        controller.recover(
            ReplayRequest("a" * 40, "b" * 40, 25),
            now=failed_status.last_failed_at + timedelta(seconds=2),
        )
    assert isinstance(raised.value.__cause__, ValueError)

    status = status_repository.get()
    assert status is not None
    assert status.last_run_result == "blocked"
    assert status.active_run_id is None
    assert status.last_error == (
        "replay execution failed: malformed replay cursor: unknown revision"
    )
    checkpoint = conn.execute(
        """
        SELECT status, failure_reason, remediation
        FROM cortex_harvester_replay_checkpoints
        """
    ).fetchone()
    assert checkpoint == (
        "failed",
        "malformed replay cursor: unknown revision",
        "manual_resume_required",
    )


def test_git_rejected_replay_revision_is_durable_and_manual_resume_required(
    conn, tmp_path
) -> None:
    """A real Git range failure cannot leave recovery active or ambiguous."""
    repository = Repo.init(tmp_path)
    with repository.config_writer() as config:
        config.set_value("user", "name", "CHIPS test")
        config.set_value("user", "email", "chips@example.invalid")
    first_file = tmp_path / "first.py"
    first_file.write_text("one = 1\n", encoding="utf-8")
    repository.index.add([first_file.name])
    first = repository.index.commit("first")
    second_file = tmp_path / "second.py"
    second_file.write_text("two = 2\n", encoding="utf-8")
    repository.index.add([second_file.name])
    second = repository.index.commit("second")

    _clear_recovery_rows(conn)
    status_repository = HarvesterStatusRepository(conn)
    failed_run_id = status_repository.mark_started(poll_interval_seconds=60)
    assert status_repository.mark_failed(
        "initial harvest interruption", failed_run_id, poll_interval_seconds=60
    )
    failed_status = status_repository.get()
    assert failed_status is not None
    assert failed_status.last_failed_at is not None

    controller = HarvesterRecoveryController(
        status_repository=status_repository,
        checkpoint_repository=ReplayCheckpointRepository(conn),
        daemon=_GitReaderReplayDaemon(str(tmp_path)),
        policy=RecoveryPolicy(initial_backoff_seconds=1),
    )

    with pytest.raises(RuntimeError, match="replay execution failed"):
        controller.recover(
            ReplayRequest("not-a-git-sha", second.hexsha, 25),
            now=failed_status.last_failed_at + timedelta(seconds=2),
        )

    status = status_repository.get()
    assert status is not None
    assert status.last_run_result == "blocked"
    assert status.active_run_id is None
    checkpoint = conn.execute(
        """
        SELECT status, failure_reason, remediation
        FROM cortex_harvester_replay_checkpoints
        """
    ).fetchone()
    assert checkpoint is not None
    assert checkpoint[0] == "failed"
    assert "not-a-git-sha" in checkpoint[1]
    assert checkpoint[2] == "manual_resume_required"
    assert first.hexsha != second.hexsha


def test_finalization_failure_terminalizes_owned_status_and_checkpoint(conn) -> None:
    """A failed replay finalization cannot strand its checkpoint as running."""
    _clear_recovery_rows(conn)
    setup_status_repository = HarvesterStatusRepository(conn)
    failed_run_id = setup_status_repository.mark_started(poll_interval_seconds=60)
    assert setup_status_repository.mark_failed(
        "initial harvest interruption", failed_run_id, poll_interval_seconds=60
    )
    failed_status = setup_status_repository.get()
    assert failed_status is not None
    assert failed_status.last_failed_at is not None

    controller = HarvesterRecoveryController(
        status_repository=_FinalizationFailingStatusRepository(conn),
        checkpoint_repository=ReplayCheckpointRepository(conn),
        daemon=_SuccessfulReplayDaemon(),
        policy=RecoveryPolicy(initial_backoff_seconds=1),
    )

    with pytest.raises(
        RuntimeError,
        match="replay status finalization failed: simulated replay finalization failure",
    ):
        controller.recover(
            ReplayRequest("a" * 40, "b" * 40, 25),
            now=failed_status.last_failed_at + timedelta(seconds=2),
        )

    status = setup_status_repository.get()
    assert status is not None
    assert status.last_run_result == "blocked"
    assert status.active_run_id is None
    checkpoint = conn.execute(
        """
        SELECT status, failure_reason, remediation
        FROM cortex_harvester_replay_checkpoints
        """
    ).fetchone()
    assert checkpoint == (
        "failed",
        "replay status finalization failed: simulated replay finalization failure",
        "manual_resume_required",
    )


def test_checkpoint_terminal_write_failure_does_not_strand_running_checkpoint(conn) -> None:
    """The blocked-status transaction closes a checkpoint a failing writer could not."""
    _clear_recovery_rows(conn)
    status_repository = HarvesterStatusRepository(conn)
    failed_run_id = status_repository.mark_started(poll_interval_seconds=60)
    assert status_repository.mark_failed(
        "initial harvest interruption", failed_run_id, poll_interval_seconds=60
    )
    failed_status = status_repository.get()
    assert failed_status is not None
    assert failed_status.last_failed_at is not None

    controller = HarvesterRecoveryController(
        status_repository=status_repository,
        checkpoint_repository=_MarkFailedFailingCheckpointRepository(conn),
        daemon=_InterruptedReplayDaemon(),
        policy=RecoveryPolicy(initial_backoff_seconds=1),
    )

    with pytest.raises(
        RuntimeError,
        match=(
            "replay execution failed and checkpoint failure could not be recorded: "
            "simulated checkpoint terminal-write failure"
        ),
    ):
        controller.recover(
            ReplayRequest("a" * 40, "b" * 40, 25),
            now=failed_status.last_failed_at + timedelta(seconds=2),
        )

    status = status_repository.get()
    assert status is not None
    assert status.last_run_result == "blocked"
    assert status.active_run_id is None
    checkpoint = conn.execute(
        """
        SELECT status, failure_reason, remediation
        FROM cortex_harvester_replay_checkpoints
        """
    ).fetchone()
    assert checkpoint == (
        "failed",
        "replay execution failed and checkpoint failure could not be recorded: "
        "simulated checkpoint terminal-write failure",
        "manual_resume_required",
    )


def test_stale_active_lease_is_fenced_before_replay(conn) -> None:
    """An expired active lease becomes explicit manual repair without replaying."""
    _clear_recovery_rows(conn)
    status_repository = HarvesterStatusRepository(conn)
    active_run_id = status_repository.mark_started(poll_interval_seconds=60)
    now = datetime.now(timezone.utc)
    conn.execute(
        """
        UPDATE cortex_harvester_status
        SET last_heartbeat_at = %s
        WHERE status_key = 'default'
        """,
        (now - timedelta(seconds=61),),
    )
    conn.commit()

    controller = HarvesterRecoveryController(
        status_repository=status_repository,
        checkpoint_repository=ReplayCheckpointRepository(conn),
        daemon=_UnexpectedReplayDaemon(),
        active_lease_timeout_seconds=60,
    )

    result = controller.recover(
        ReplayRequest("a" * 40, "b" * 40, 25),
        now=now,
    )

    assert result.action == "manual_repair"
    assert result.reason == "stale_active_lease_fenced"
    status = status_repository.get()
    assert status is not None
    assert status.last_run_result == "blocked"
    assert status.active_run_id is None
    assert status.last_error == "active lease heartbeat expired"
    assert active_run_id is not None


def test_replay_success_finalizes_checkpoint_and_owned_status(conn) -> None:
    """A bounded replay reaches one atomic successful terminal state."""
    _clear_recovery_rows(conn)
    status_repository = HarvesterStatusRepository(conn)
    failed_run_id = status_repository.mark_started(poll_interval_seconds=60)
    assert status_repository.mark_failed(
        "initial harvest interruption", failed_run_id, poll_interval_seconds=60
    )
    failed_status = status_repository.get()
    assert failed_status is not None
    assert failed_status.last_failed_at is not None
    replay_daemon = _SuccessfulReplayDaemon()
    request = ReplayRequest("a" * 40, "b" * 40, 25)
    controller = HarvesterRecoveryController(
        status_repository=status_repository,
        checkpoint_repository=ReplayCheckpointRepository(conn),
        daemon=replay_daemon,
        policy=RecoveryPolicy(initial_backoff_seconds=1),
    )

    result = controller.recover(
        request,
        now=failed_status.last_failed_at + timedelta(seconds=2),
    )

    assert result.action == "replay"
    assert result.replayed_count == 3
    assert replay_daemon.called_with is not None
    assert replay_daemon.called_with[:3] == ("a" * 40, "b" * 40, 25)
    assert replay_daemon.called_with[4] is False
    status = status_repository.get()
    assert status is not None
    assert status.last_run_result == "succeeded"
    assert status.active_run_id is None
    checkpoint = conn.execute(
        "SELECT status FROM cortex_harvester_replay_checkpoints"
    ).fetchone()
    assert checkpoint == ("succeeded",)


def test_manual_resume_replays_only_after_blocked_status(conn) -> None:
    """An operator-approved range resumes a blocked replay through one owner."""
    _clear_recovery_rows(conn)
    status_repository = HarvesterStatusRepository(conn)
    failed_run_id = status_repository.mark_started(poll_interval_seconds=60)
    assert status_repository.mark_failed(
        "initial harvest interruption", failed_run_id, poll_interval_seconds=60
    )
    replay_run_id = status_repository.mark_replaying(poll_interval_seconds=60)
    assert status_repository.mark_blocked(
        "manual repair required", replay_run_id, poll_interval_seconds=60
    )
    replay_daemon = _SuccessfulReplayDaemon()
    controller = HarvesterRecoveryController(
        status_repository=status_repository,
        checkpoint_repository=ReplayCheckpointRepository(conn),
        daemon=replay_daemon,
    )

    result = controller.resume_blocked(ReplayRequest("a" * 40, "b" * 40, 25))

    assert result.action == "replay"
    assert result.reason == "operator_resumed_blocked_replay"
    assert result.replayed_count == 3
    assert replay_daemon.called_with is not None
    status = status_repository.get()
    assert status is not None
    assert status.last_run_result == "succeeded"
    assert status.active_run_id is None
    checkpoint = conn.execute(
        "SELECT status, attempt_number FROM cortex_harvester_replay_checkpoints"
    ).fetchone()
    assert checkpoint == ("succeeded", 1)
