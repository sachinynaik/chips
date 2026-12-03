"""Durable checkpoints for bounded harvester recovery ranges."""

from __future__ import annotations

from uuid import UUID

import psycopg

from chips.harvester.recovery import ReplayRequest


class ReplayCheckpointRepository:
    """Persist replay progress separately from raw commit truth."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def record_started(
        self,
        run_id: UUID,
        request: ReplayRequest,
        *,
        attempt_number: int,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO cortex_harvester_replay_checkpoints (
                run_id,
                start_exclusive_sha,
                end_inclusive_sha,
                max_commits,
                attempt_number,
                status
            )
            VALUES (%s, %s, %s, %s, %s, 'running')
            """,
            (
                run_id,
                request.start_exclusive_sha,
                request.end_inclusive_sha,
                request.limit,
                attempt_number,
            ),
        )
        self._conn.commit()

    def mark_succeeded(self, run_id: UUID) -> None:
        self._finish(run_id, status="succeeded")

    def mark_failed(self, run_id: UUID, error: str) -> None:
        self._finish(run_id, status="failed", failure_reason=error)

    def _finish(
        self,
        run_id: UUID,
        *,
        status: str,
        failure_reason: str | None = None,
    ) -> None:
        if status == "failed":
            row = self._conn.execute(
                """
                UPDATE cortex_harvester_replay_checkpoints
                SET
                    status = 'failed',
                    failure_reason = %s,
                    remediation = 'manual_resume_required',
                    finished_at = now(),
                    updated_at = now()
                WHERE run_id = %s AND status = 'running'
                RETURNING status
                """,
                (failure_reason, run_id),
            ).fetchone()
        else:
            row = self._conn.execute(
                """
                UPDATE cortex_harvester_replay_checkpoints
                SET status = 'succeeded', finished_at = now(), updated_at = now()
                WHERE run_id = %s AND status = 'running'
                RETURNING status
                """,
                (run_id,),
            ).fetchone()
        if row is None:
            raise RuntimeError("replay checkpoint is not running")
        self._conn.commit()
