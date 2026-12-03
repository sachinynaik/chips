from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _clear_status(conn) -> None:
    conn.execute("TRUNCATE cortex_harvester_status")
    conn.commit()


def test_harvester_status_repository_round_trips_run_state(conn):
    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    repo = HarvesterStatusRepository(conn)

    failed_run_id = repo.mark_started(poll_interval_seconds=60)
    assert repo.heartbeat(failed_run_id) is True
    assert repo.mark_failed("boom", failed_run_id, poll_interval_seconds=60) is True
    status = repo.get()

    assert status is not None
    assert status.last_run_result == "failed"
    assert status.consecutive_failures == 1
    assert status.last_error == "boom"
    assert status.poll_interval_seconds == 60
    assert status.last_started_at is not None
    assert status.last_finished_at is not None
    assert status.last_failed_at is not None
    assert status.active_run_id is None
    assert status.last_heartbeat_at is not None

    succeeded_run_id = repo.mark_started(poll_interval_seconds=60)
    assert repo.mark_succeeded(succeeded_run_id, poll_interval_seconds=60) is True
    status = repo.get()

    assert status is not None
    assert status.last_run_result == "succeeded"
    assert status.consecutive_failures == 0
    assert status.last_error is None
    assert status.poll_interval_seconds == 60
    assert status.last_succeeded_at is not None


def test_harvester_status_repository_accumulates_consecutive_failures(conn):
    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    repo = HarvesterStatusRepository(conn)

    first_run_id = repo.mark_started(poll_interval_seconds=60)
    repo.mark_failed("boom-1", first_run_id, poll_interval_seconds=60)
    second_run_id = repo.mark_started(poll_interval_seconds=60)
    repo.mark_failed("boom-2", second_run_id, poll_interval_seconds=60)

    status = repo.get()

    assert status is not None
    assert status.last_run_result == "failed"
    assert status.consecutive_failures == 2
    assert status.last_error == "boom-2"
    assert status.poll_interval_seconds == 60


def test_harvester_status_repository_round_trips_replaying_and_blocked_states(conn):
    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    repo = HarvesterStatusRepository(conn)

    failed_run_id = repo.mark_started(poll_interval_seconds=60)
    assert repo.mark_failed("replay required", failed_run_id, poll_interval_seconds=60)
    replay_run_id = repo.mark_replaying(poll_interval_seconds=60)
    status = repo.get()

    assert status is not None
    assert status.last_run_result == "replaying"
    assert status.consecutive_failures == 1
    assert status.last_error == "replay required"
    assert status.poll_interval_seconds == 60

    assert repo.mark_blocked("manual repair required", replay_run_id, poll_interval_seconds=60)
    status = repo.get()

    assert status is not None
    assert status.last_run_result == "blocked"
    assert status.last_error == "manual repair required"
    assert status.poll_interval_seconds == 60


def test_harvester_status_repository_finalizes_replay_and_checkpoint_atomically(conn):
    from chips.harvester.recovery import ReplayRequest
    from chips.harvester.replay_checkpoint_repository import ReplayCheckpointRepository
    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    status_repo = HarvesterStatusRepository(conn)
    failed_run_id = status_repo.mark_started(poll_interval_seconds=60)
    assert status_repo.mark_failed(
        "replay required", failed_run_id, poll_interval_seconds=60
    )
    replay_run_id = status_repo.mark_replaying(poll_interval_seconds=60)
    ReplayCheckpointRepository(conn).record_started(
        replay_run_id,
        ReplayRequest("base-sha", "target-sha", 25),
        attempt_number=1,
    )

    assert status_repo.finalize_replay(replay_run_id, poll_interval_seconds=60)

    status = status_repo.get()
    checkpoint = conn.execute(
        "SELECT status FROM cortex_harvester_replay_checkpoints WHERE run_id = %s",
        (replay_run_id,),
    ).fetchone()
    assert status is not None
    assert status.last_run_result == "succeeded"
    assert status.active_run_id is None
    assert checkpoint == ("succeeded",)

def test_harvester_status_repository_rejects_stale_run_owner_updates(conn):
    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    repo = HarvesterStatusRepository(conn)
    active_run_id = repo.mark_started(poll_interval_seconds=60)

    from uuid import uuid4

    stale_run_id = uuid4()
    assert repo.heartbeat(stale_run_id) is False
    assert repo.mark_succeeded(stale_run_id, poll_interval_seconds=60) is False
    assert repo.mark_failed("stale", stale_run_id, poll_interval_seconds=60) is False
    assert repo.mark_blocked("stale", stale_run_id, poll_interval_seconds=60) is False

    status = repo.get()
    assert status is not None
    assert status.last_run_result == "running"
    assert status.active_run_id == active_run_id


def test_harvester_status_repository_refuses_a_second_start_while_a_run_owns_the_lease(conn):
    import pytest

    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    repo = HarvesterStatusRepository(conn)

    # running
    active_run_id = repo.mark_started(poll_interval_seconds=60)
    with pytest.raises(RuntimeError, match="already active or blocked"):
        repo.mark_started(poll_interval_seconds=60)
    conn.rollback()
    status = repo.get()
    assert status is not None
    assert status.last_run_result == "running"
    assert status.active_run_id == active_run_id

    # replaying
    assert repo.mark_failed("replay required", active_run_id, poll_interval_seconds=60)
    replay_run_id = repo.mark_replaying(poll_interval_seconds=60)
    with pytest.raises(RuntimeError, match="already active or blocked"):
        repo.mark_started(poll_interval_seconds=60)
    conn.rollback()
    status = repo.get()
    assert status is not None
    assert status.last_run_result == "replaying"
    assert status.active_run_id == replay_run_id

    # blocked: only resume_blocked may restart it
    assert repo.mark_blocked("manual repair required", replay_run_id, poll_interval_seconds=60)
    with pytest.raises(RuntimeError, match="already active or blocked"):
        repo.mark_started(poll_interval_seconds=60)
    conn.rollback()
    status = repo.get()
    assert status is not None
    assert status.last_run_result == "blocked"
    assert status.active_run_id is None


def test_harvester_status_repository_fences_only_an_expired_owned_lease(conn):
    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    repo = HarvesterStatusRepository(conn)
    active_run_id = repo.mark_started(poll_interval_seconds=60)
    conn.execute(
        """
        UPDATE cortex_harvester_status
        SET last_heartbeat_at = now() - interval '10 minutes'
        WHERE status_key = 'default'
        """
    )
    conn.commit()

    assert repo.fence_stale_active_lease(
        "active lease heartbeat expired",
        active_run_id,
        stale_before=datetime.now(timezone.utc) - timedelta(minutes=5),
        poll_interval_seconds=60,
    )

    status = repo.get()
    assert status is not None
    assert status.last_run_result == "blocked"
    assert status.active_run_id is None
    assert status.last_error == "active lease heartbeat expired"


def test_harvester_status_repository_preserves_a_fresh_active_lease(conn):
    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    repo = HarvesterStatusRepository(conn)
    active_run_id = repo.mark_started(poll_interval_seconds=60)

    assert not repo.fence_stale_active_lease(
        "active lease heartbeat expired",
        active_run_id,
        stale_before=datetime.now(timezone.utc) - timedelta(minutes=5),
        poll_interval_seconds=60,
    )

    status = repo.get()
    assert status is not None
    assert status.last_run_result == "running"
    assert status.active_run_id == active_run_id


def test_fencing_stale_replay_lease_terminalizes_its_running_checkpoint(conn):
    from chips.harvester.recovery import ReplayRequest
    from chips.harvester.replay_checkpoint_repository import ReplayCheckpointRepository
    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    repo = HarvesterStatusRepository(conn)
    failed_run_id = repo.mark_started(poll_interval_seconds=60)
    assert repo.mark_failed("replay required", failed_run_id, poll_interval_seconds=60)
    replay_run_id = repo.mark_replaying(poll_interval_seconds=60)
    ReplayCheckpointRepository(conn).record_started(
        replay_run_id,
        ReplayRequest("base-sha", "target-sha", 25),
        attempt_number=1,
    )
    conn.execute(
        "UPDATE cortex_harvester_status SET last_heartbeat_at = now() - interval '10 minutes'"
    )
    conn.commit()

    assert repo.fence_stale_active_lease(
        "active lease heartbeat expired",
        replay_run_id,
        stale_before=datetime.now(timezone.utc) - timedelta(minutes=5),
        poll_interval_seconds=60,
    )

    checkpoint = conn.execute(
        """
        SELECT status, failure_reason, remediation
        FROM cortex_harvester_replay_checkpoints
        WHERE run_id = %s
        """,
        (replay_run_id,),
    ).fetchone()
    assert checkpoint == (
        "failed",
        "active lease heartbeat expired",
        "manual_resume_required",
    )


def test_harvester_status_repository_requires_explicit_fenced_block_resume(conn):
    from chips.harvester.status_repository import HarvesterStatusRepository

    _clear_status(conn)
    repo = HarvesterStatusRepository(conn)

    failed_run_id = repo.mark_started(poll_interval_seconds=60)
    assert repo.mark_failed("replay source failure", failed_run_id) is True
    former_run_id = repo.mark_replaying(poll_interval_seconds=60)
    assert repo.mark_blocked(
        "manual repair required",
        former_run_id,
        poll_interval_seconds=60,
    ) is True

    blocked = repo.get()
    assert blocked is not None
    assert blocked.last_run_result == "blocked"
    assert blocked.active_run_id is None

    resumed_run_id = repo.resume_blocked(poll_interval_seconds=60)
    assert resumed_run_id != former_run_id

    resumed = repo.get()
    assert resumed is not None
    assert resumed.last_run_result == "replaying"
    assert resumed.active_run_id == resumed_run_id
    assert repo.mark_blocked(
        "stale former owner",
        former_run_id,
        poll_interval_seconds=60,
    ) is False

    final_status = repo.get()
    assert final_status is not None
    assert final_status.last_run_result == "replaying"
    assert final_status.active_run_id == resumed_run_id
