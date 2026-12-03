from __future__ import annotations

from uuid import uuid4


def _clear_checkpoints(conn) -> None:
    conn.execute("TRUNCATE cortex_harvester_replay_checkpoints")
    conn.commit()


def test_replay_checkpoint_repository_persists_terminal_lifecycle(conn):
    from chips.harvester.recovery import ReplayRequest
    from chips.harvester.replay_checkpoint_repository import ReplayCheckpointRepository

    _clear_checkpoints(conn)
    repo = ReplayCheckpointRepository(conn)
    request = ReplayRequest(
        start_exclusive_sha="a" * 40,
        end_inclusive_sha="b" * 40,
        limit=25,
    )

    succeeded_run_id = uuid4()
    repo.record_started(succeeded_run_id, request, attempt_number=2)
    row = conn.execute(
        """
        SELECT start_exclusive_sha, end_inclusive_sha, max_commits, attempt_number, status
        FROM cortex_harvester_replay_checkpoints
        WHERE run_id = %s
        """,
        (succeeded_run_id,),
    ).fetchone()

    assert row == ("a" * 40, "b" * 40, 25, 2, "running")

    repo.mark_succeeded(succeeded_run_id)
    succeeded_row = conn.execute(
        """
        SELECT status, finished_at
        FROM cortex_harvester_replay_checkpoints
        WHERE run_id = %s
        """,
        (succeeded_run_id,),
    ).fetchone()

    assert succeeded_row is not None
    assert succeeded_row[0] == "succeeded"
    assert succeeded_row[1] is not None

    failed_run_id = uuid4()
    repo.record_started(failed_run_id, request, attempt_number=3)
    repo.mark_failed(failed_run_id, "embedding provider unavailable")
    failed_row = conn.execute(
        """
        SELECT status, failure_reason, remediation, finished_at
        FROM cortex_harvester_replay_checkpoints
        WHERE run_id = %s
        """,
        (failed_run_id,),
    ).fetchone()

    assert failed_row is not None
    assert failed_row[0] == "failed"
    assert failed_row[1] == "embedding provider unavailable"
    assert failed_row[2] == "manual_resume_required"
    assert failed_row[3] is not None
