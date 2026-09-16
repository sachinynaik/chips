from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock
from uuid import UUID

import pytest


def test_mark_started_upserts_running_status():
    from chips.harvester import status_repository
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    run_id = UUID("11111111-1111-1111-1111-111111111111")
    status_repository.uuid4 = MagicMock(return_value=run_id)
    repo = HarvesterStatusRepository(conn)

    assert repo.mark_started(poll_interval_seconds=60) == run_id

    sql = conn.execute.call_args.args[0]
    params = conn.execute.call_args.args[1]
    assert "INSERT INTO cortex_harvester_status" in sql
    assert "active_run_id" in sql
    assert "last_heartbeat_at" in sql
    assert "last_run_result = 'running'" in sql
    assert "poll_interval_seconds" in sql
    assert params == (run_id, 60, run_id, 60)
    conn.commit.assert_called_once_with()


def test_mark_started_refuses_to_overwrite_active_or_blocked_run():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None

    with pytest.raises(RuntimeError, match="active or blocked"):
        HarvesterStatusRepository(conn).mark_started(poll_interval_seconds=60)

    sql = " ".join(conn.execute.call_args.args[0].split())
    assert "last_run_result NOT IN ('running', 'replaying', 'blocked')" in sql
    conn.commit.assert_not_called()


def test_mark_succeeded_resets_failures_and_clears_error():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    repo = HarvesterStatusRepository(conn)
    run_id = UUID("22222222-2222-2222-2222-222222222222")

    repo.mark_succeeded(run_id, poll_interval_seconds=60)

    sql = conn.execute.call_args.args[0]
    params = conn.execute.call_args.args[1]
    assert "last_run_result = 'succeeded'" in sql
    assert "active_run_id = %s" in sql
    assert "last_run_result IN ('running', 'replaying')" in sql
    assert "active_run_id = NULL" in sql
    assert "consecutive_failures = 0" in sql
    assert "last_error = NULL" in sql
    assert "poll_interval_seconds" in sql
    assert params == (60, run_id)
    conn.commit.assert_called_once_with()


def test_heartbeat_updates_only_the_active_run_owner():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = ("running",)
    run_id = UUID("33333333-3333-3333-3333-333333333333")

    assert HarvesterStatusRepository(conn).heartbeat(run_id) is True

    sql, params = conn.execute.call_args.args
    assert "last_heartbeat_at = now()" in sql
    assert "active_run_id = %s" in sql
    assert "last_run_result IN ('running', 'replaying')" in sql
    assert params == (run_id,)
    conn.commit.assert_called_once_with()


def test_heartbeat_refuses_to_mutate_a_fenced_or_inactive_run():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None

    assert (
        HarvesterStatusRepository(conn).heartbeat(
            UUID("44444444-4444-4444-4444-444444444444")
        )
        is False
    )
    conn.commit.assert_not_called()


def test_mark_failed_increments_failures_and_persists_error():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    repo = HarvesterStatusRepository(conn)
    run_id = UUID("55555555-5555-5555-5555-555555555555")

    repo.mark_failed("boom", run_id, poll_interval_seconds=60)

    sql, params = conn.execute.call_args.args
    assert "last_run_result = 'failed'" in sql
    assert "active_run_id = %s" in sql
    assert "last_run_result IN ('running', 'replaying')" in sql
    assert "active_run_id = NULL" in sql
    assert "consecutive_failures = cortex_harvester_status.consecutive_failures + 1" in sql
    assert "poll_interval_seconds" in sql
    assert params == ("boom", 60, run_id)
    conn.commit.assert_called_once_with()


def test_mark_replaying_sets_replay_run_state():
    from chips.harvester import status_repository
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    run_id = UUID("66666666-6666-6666-6666-666666666666")
    status_repository.uuid4 = MagicMock(return_value=run_id)
    repo = HarvesterStatusRepository(conn)

    assert repo.mark_replaying(poll_interval_seconds=60) == run_id

    sql = conn.execute.call_args.args[0]
    params = conn.execute.call_args.args[1]
    assert sql.lstrip().startswith("UPDATE cortex_harvester_status")
    assert "last_run_result = 'replaying'" in sql
    assert "active_run_id" in sql
    assert "last_heartbeat_at" in sql
    assert "last_run_result = 'failed'" in sql
    assert "INSERT INTO" not in sql
    assert "consecutive_failures" not in sql
    assert "last_error" not in sql
    assert params == (run_id, 60)
    conn.commit.assert_called_once_with()


def test_mark_replaying_requires_a_failed_status_row():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None

    with pytest.raises(RuntimeError, match="failed state"):
        HarvesterStatusRepository(conn).mark_replaying(poll_interval_seconds=60)

    conn.commit.assert_not_called()


def test_finalize_replay_commits_status_and_checkpoint_together():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.side_effect = [("succeeded",), ("succeeded",)]
    run_id = UUID("77777777-7777-7777-7777-777777777777")

    assert HarvesterStatusRepository(conn).finalize_replay(
        run_id, poll_interval_seconds=60
    )

    checkpoint_sql = conn.execute.call_args_list[0].args[0]
    status_sql = conn.execute.call_args_list[1].args[0]
    assert "cortex_harvester_replay_checkpoints" in checkpoint_sql
    assert "status = 'succeeded'" in checkpoint_sql
    assert "cortex_harvester_status" in status_sql
    assert "active_run_id = NULL" in status_sql
    conn.commit.assert_called_once_with()
    conn.rollback.assert_not_called()


def test_finalize_replay_rolls_back_when_status_lease_is_lost():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.side_effect = [("succeeded",), None]

    assert not HarvesterStatusRepository(conn).finalize_replay(
        UUID("88888888-8888-8888-8888-888888888888"), poll_interval_seconds=60
    )

    conn.rollback.assert_called_once_with()
    conn.commit.assert_not_called()


def test_mark_replaying_refuses_to_overwrite_an_active_or_blocked_run():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None

    with pytest.raises(RuntimeError, match="existing failed state"):
        HarvesterStatusRepository(conn).mark_replaying(poll_interval_seconds=60)

    sql = " ".join(conn.execute.call_args.args[0].split())
    assert "WHERE status_key = 'default' AND last_run_result = 'failed'" in sql
    conn.commit.assert_not_called()


def test_mark_blocked_persists_block_reason():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    repo = HarvesterStatusRepository(conn)
    run_id = UUID("77777777-7777-7777-7777-777777777777")

    repo.mark_blocked("manual repair required", run_id, poll_interval_seconds=60)

    assert conn.execute.call_count == 2
    status_sql, status_params = conn.execute.call_args_list[0].args
    assert "last_run_result = 'blocked'" in status_sql
    assert "active_run_id = %s" in status_sql
    assert "last_run_result IN ('running', 'replaying')" in status_sql
    assert "active_run_id = NULL" in status_sql
    assert "last_error = %s" in status_sql
    assert "poll_interval_seconds" in status_sql
    assert status_params == ("manual repair required", 60, run_id)

    checkpoint_sql, checkpoint_params = conn.execute.call_args_list[1].args
    assert "cortex_harvester_replay_checkpoints" in checkpoint_sql
    assert "status = 'failed'" in checkpoint_sql
    assert "remediation = 'manual_resume_required'" in checkpoint_sql
    assert checkpoint_params == ("manual repair required", run_id)
    conn.commit.assert_called_once_with()


def test_fence_stale_active_lease_blocks_only_the_owned_expired_lease():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = ("blocked",)
    run_id = UUID("88888888-8888-8888-8888-888888888888")
    stale_before = datetime(2026, 9, 8, 11, 55, tzinfo=timezone.utc)

    assert HarvesterStatusRepository(conn).fence_stale_active_lease(
        "active lease heartbeat expired",
        run_id,
        stale_before=stale_before,
        poll_interval_seconds=60,
    )

    sql, params = conn.execute.call_args.args
    assert "last_run_result = 'blocked'" in sql
    assert "active_run_id = %s" in sql
    assert "last_run_result IN ('running', 'replaying')" in sql
    assert "last_heartbeat_at <= %s" in sql
    assert "active_run_id = NULL" in sql
    assert params == (
        "active lease heartbeat expired",
        60,
        run_id,
        stale_before,
        "active lease heartbeat expired",
        run_id,
    )
    conn.commit.assert_called_once_with()


def test_block_failed_requires_a_terminal_failed_state_without_an_active_lease():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = ("blocked",)

    assert (
        HarvesterStatusRepository(conn).block_failed(
            "failure budget exhausted", poll_interval_seconds=60
        )
        is True
    )

    sql, params = conn.execute.call_args.args
    assert "last_run_result = 'blocked'" in sql
    assert "last_run_result = 'failed'" in sql
    assert "active_run_id IS NULL" in sql
    assert params == ("failure budget exhausted", 60)
    conn.commit.assert_called_once_with()


def test_resume_blocked_acquires_a_new_replay_lease_only_from_blocked_state():
    from chips.harvester import status_repository
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    run_id = UUID("14141414-1414-1414-1414-141414141414")
    status_repository.uuid4 = MagicMock(return_value=run_id)
    conn.execute.return_value.fetchone.return_value = (run_id,)

    assert (
        HarvesterStatusRepository(conn).resume_blocked(poll_interval_seconds=60)
        == run_id
    )

    sql, params = conn.execute.call_args.args
    assert "last_run_result = 'replaying'" in sql
    assert "WHERE status_key = 'default'" in sql
    assert "last_run_result = 'blocked'" in sql
    assert "active_run_id = %s" in sql
    assert params == (run_id, 60)
    conn.commit.assert_called_once_with()


def test_get_returns_none_when_no_status_row_exists():
    from chips.harvester.status_repository import HarvesterStatusRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None

    repo = HarvesterStatusRepository(conn)

    assert repo.get() is None


def test_get_returns_status_dataclass():
    from chips.harvester.status_repository import HarvesterRunStatus, HarvesterStatusRepository

    ts = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (
        ts,
        ts,
        ts,
        None,
        0,
        None,
        "succeeded",
        60,
        ts,
        None,
        None,
    )

    repo = HarvesterStatusRepository(conn)

    assert repo.get() == HarvesterRunStatus(
        last_started_at=ts,
        last_finished_at=ts,
        last_succeeded_at=ts,
        last_failed_at=None,
        consecutive_failures=0,
        last_error=None,
        last_run_result="succeeded",
        poll_interval_seconds=60,
        updated_at=ts,
        active_run_id=None,
        last_heartbeat_at=None,
    )
