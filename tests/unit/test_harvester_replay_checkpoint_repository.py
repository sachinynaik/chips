from __future__ import annotations

from unittest.mock import MagicMock
from uuid import UUID

from chips.harvester.recovery import ReplayRequest


def test_record_started_persists_explicit_range_and_attempt_number():
    from chips.harvester.replay_checkpoint_repository import ReplayCheckpointRepository

    conn = MagicMock()
    run_id = UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")
    request = ReplayRequest("base-sha", "target-sha", 25)

    ReplayCheckpointRepository(conn).record_started(
        run_id, request, attempt_number=2
    )

    sql, params = conn.execute.call_args.args
    assert "INSERT INTO cortex_harvester_replay_checkpoints" in sql
    assert "'running'" in sql
    assert params == (run_id, "base-sha", "target-sha", 25, 2)
    conn.commit.assert_called_once_with()


def test_mark_succeeded_requires_the_running_checkpoint():
    from chips.harvester.replay_checkpoint_repository import ReplayCheckpointRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = ("succeeded",)
    run_id = UUID("12121212-1212-1212-1212-121212121212")

    ReplayCheckpointRepository(conn).mark_succeeded(run_id)

    sql, params = conn.execute.call_args.args
    assert "status = 'succeeded'" in sql
    assert "status = 'running'" in sql
    assert params == (run_id,)
    conn.commit.assert_called_once_with()


def test_mark_failed_records_remediation_and_fails_closed_when_missing():
    from chips.harvester.replay_checkpoint_repository import ReplayCheckpointRepository

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    run_id = UUID("13131313-1313-1313-1313-131313131313")

    try:
        ReplayCheckpointRepository(conn).mark_failed(run_id, "embedder unavailable")
        assert False, "expected missing checkpoint failure"
    except RuntimeError as exc:
        assert str(exc) == "replay checkpoint is not running"

    sql, params = conn.execute.call_args.args
    assert "status = 'failed'" in sql
    assert "remediation = 'manual_resume_required'" in sql
    assert params == ("embedder unavailable", run_id)
    conn.commit.assert_not_called()
