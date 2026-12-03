from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

import psycopg


@dataclass(frozen=True)
class HarvesterRunStatus:
    last_started_at: datetime | None
    last_finished_at: datetime | None
    last_succeeded_at: datetime | None
    last_failed_at: datetime | None
    consecutive_failures: int
    last_error: str | None
    last_run_result: str | None
    poll_interval_seconds: int | None
    updated_at: datetime | None
    active_run_id: UUID | None = None
    last_heartbeat_at: datetime | None = None


class HarvesterStatusRepository:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def get(self) -> HarvesterRunStatus | None:
        row = self._conn.execute(
            """
            SELECT
                last_started_at,
                last_finished_at,
                last_succeeded_at,
                last_failed_at,
                consecutive_failures,
                last_error,
                last_run_result,
                poll_interval_seconds,
                updated_at,
                active_run_id,
                last_heartbeat_at
            FROM cortex_harvester_status
            WHERE status_key = 'default'
            """
        ).fetchone()
        if row is None:
            return None
        return HarvesterRunStatus(
            last_started_at=row[0],
            last_finished_at=row[1],
            last_succeeded_at=row[2],
            last_failed_at=row[3],
            consecutive_failures=row[4],
            last_error=row[5],
            last_run_result=row[6],
            poll_interval_seconds=row[7],
            updated_at=row[8],
            active_run_id=row[9],
            last_heartbeat_at=row[10],
        )

    def mark_started(self, *, poll_interval_seconds: int | None = None) -> UUID:
        run_id = uuid4()
        row = self._conn.execute(
            """
            INSERT INTO cortex_harvester_status (
                status_key,
                last_started_at,
                last_run_result,
                active_run_id,
                poll_interval_seconds,
                last_heartbeat_at,
                updated_at
            )
            VALUES ('default', now(), 'running', %s, %s, now(), now())
            ON CONFLICT (status_key)
            DO UPDATE SET
                last_started_at = now(),
                last_run_result = 'running',
                active_run_id = %s,
                poll_interval_seconds = %s,
                last_heartbeat_at = now(),
                updated_at = now()
            WHERE cortex_harvester_status.last_run_result IS NULL
                OR cortex_harvester_status.last_run_result
                    NOT IN ('running', 'replaying', 'blocked')
            RETURNING active_run_id
            """,
            (run_id, poll_interval_seconds, run_id, poll_interval_seconds),
        ).fetchone()
        if row is None:
            raise RuntimeError("harvester run is already active or blocked")
        self._conn.commit()
        return run_id

    def heartbeat(self, run_id: UUID) -> bool:
        """Refresh an owned active lease without mutating daemon work."""
        row = self._conn.execute(
            """
            UPDATE cortex_harvester_status
            SET last_heartbeat_at = now(), updated_at = now()
            WHERE status_key = 'default'
                AND active_run_id = %s
                AND last_run_result IN ('running', 'replaying')
            RETURNING last_run_result
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            return False
        self._conn.commit()
        return True

    def mark_succeeded(
        self,
        run_id: UUID,
        *,
        poll_interval_seconds: int | None = None,
    ) -> bool:
        row = self._conn.execute(
            """
            UPDATE cortex_harvester_status
            SET
                last_finished_at = now(),
                last_succeeded_at = now(),
                consecutive_failures = 0,
                last_error = NULL,
                last_run_result = 'succeeded',
                active_run_id = NULL,
                poll_interval_seconds = %s,
                updated_at = now()
            WHERE status_key = 'default'
                AND active_run_id = %s
                AND last_run_result IN ('running', 'replaying')
            RETURNING last_run_result
            """,
            (poll_interval_seconds, run_id),
        ).fetchone()
        if row is None:
            return False
        self._conn.commit()
        return True

    def mark_failed(
        self,
        error: str,
        run_id: UUID,
        *,
        poll_interval_seconds: int | None = None,
    ) -> bool:
        row = self._conn.execute(
            """
            UPDATE cortex_harvester_status
            SET
                last_finished_at = now(),
                last_failed_at = now(),
                consecutive_failures = cortex_harvester_status.consecutive_failures + 1,
                last_error = %s,
                last_run_result = 'failed',
                active_run_id = NULL,
                poll_interval_seconds = %s,
                updated_at = now()
            WHERE status_key = 'default'
                AND active_run_id = %s
                AND last_run_result IN ('running', 'replaying')
            RETURNING last_run_result
            """,
            (error, poll_interval_seconds, run_id),
        ).fetchone()
        if row is None:
            return False
        self._conn.commit()
        return True

    def mark_replaying(self, *, poll_interval_seconds: int | None = None) -> UUID:
        run_id = uuid4()
        row = self._conn.execute(
            """
            UPDATE cortex_harvester_status
            SET
                last_started_at = now(),
                last_run_result = 'replaying',
                active_run_id = %s,
                poll_interval_seconds = %s,
                last_heartbeat_at = now(),
                updated_at = now()
            WHERE status_key = 'default' AND last_run_result = 'failed'
            RETURNING active_run_id
            """,
            (run_id, poll_interval_seconds),
        ).fetchone()
        if row is None:
            raise RuntimeError("harvester replay requires an existing failed state")
        self._conn.commit()
        return run_id

    def finalize_replay(
        self,
        run_id: UUID,
        *,
        poll_interval_seconds: int | None = None,
    ) -> bool:
        """Atomically finalize an owned replay status and its checkpoint."""
        try:
            checkpoint = self._conn.execute(
                """
                UPDATE cortex_harvester_replay_checkpoints
                SET status = 'succeeded', finished_at = now(), updated_at = now()
                WHERE run_id = %s AND status = 'running'
                RETURNING status
                """,
                (run_id,),
            ).fetchone()
            if checkpoint is None:
                self._conn.rollback()
                return False

            status = self._conn.execute(
                """
                UPDATE cortex_harvester_status
                SET
                    last_finished_at = now(),
                    last_succeeded_at = now(),
                    consecutive_failures = 0,
                    last_error = NULL,
                    last_run_result = 'succeeded',
                    active_run_id = NULL,
                    poll_interval_seconds = %s,
                    updated_at = now()
                WHERE status_key = 'default'
                    AND active_run_id = %s
                    AND last_run_result = 'replaying'
                RETURNING last_run_result
                """,
                (poll_interval_seconds, run_id),
            ).fetchone()
            if status is None:
                self._conn.rollback()
                return False
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    def mark_blocked(
        self,
        error: str,
        run_id: UUID,
        *,
        poll_interval_seconds: int | None = None,
    ) -> bool:
        """Atomically block an owned run and terminalize its running checkpoint."""
        try:
            row = self._conn.execute(
                """
                UPDATE cortex_harvester_status
                SET
                    last_finished_at = now(),
                    last_error = %s,
                    last_run_result = 'blocked',
                    active_run_id = NULL,
                    poll_interval_seconds = %s,
                    updated_at = now()
                WHERE status_key = 'default'
                    AND active_run_id = %s
                    AND last_run_result IN ('running', 'replaying')
                RETURNING last_run_result
                """,
                (error, poll_interval_seconds, run_id),
            ).fetchone()
            if row is None:
                self._conn.rollback()
                return False
            self._conn.execute(
                """
                UPDATE cortex_harvester_replay_checkpoints
                SET
                    status = 'failed',
                    failure_reason = %s,
                    remediation = 'manual_resume_required',
                    finished_at = now(),
                    updated_at = now()
                WHERE run_id = %s AND status = 'running'
                """,
                (error, run_id),
            )
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    def fence_stale_active_lease(
        self,
        error: str,
        run_id: UUID,
        *,
        stale_before: datetime,
        poll_interval_seconds: int | None = None,
    ) -> bool:
        """Block only the owned lease whose heartbeat is provably expired."""

        row = self._conn.execute(
            """
            WITH fenced_status AS (
                UPDATE cortex_harvester_status
                SET
                    last_finished_at = now(),
                    last_error = %s,
                    last_run_result = 'blocked',
                    active_run_id = NULL,
                    poll_interval_seconds = %s,
                    updated_at = now()
                WHERE status_key = 'default'
                    AND active_run_id = %s
                    AND last_run_result IN ('running', 'replaying')
                    AND (last_heartbeat_at IS NULL OR last_heartbeat_at <= %s)
                RETURNING active_run_id
            ), checkpoint AS (
                UPDATE cortex_harvester_replay_checkpoints
                SET
                    status = 'failed',
                    failure_reason = %s,
                    remediation = 'manual_resume_required',
                    finished_at = now(),
                    updated_at = now()
                WHERE run_id = %s
                    AND status = 'running'
                    AND EXISTS (SELECT 1 FROM fenced_status)
            )
            SELECT active_run_id FROM fenced_status
            """,
            (error, poll_interval_seconds, run_id, stale_before, error, run_id),
        ).fetchone()
        if row is None:
            return False
        self._conn.commit()
        return True

    def block_failed(
        self,
        error: str,
        *,
        poll_interval_seconds: int | None = None,
    ) -> bool:
        """Block a failed run only after the recovery controller exhausts retry."""
        row = self._conn.execute(
            """
            UPDATE cortex_harvester_status
            SET
                last_finished_at = now(),
                last_error = %s,
                last_run_result = 'blocked',
                poll_interval_seconds = %s,
                updated_at = now()
            WHERE status_key = 'default'
                AND last_run_result = 'failed'
                AND active_run_id IS NULL
            RETURNING last_run_result
            """,
            (error, poll_interval_seconds),
        ).fetchone()
        if row is None:
            return False
        self._conn.commit()
        return True

    def resume_blocked(self, *, poll_interval_seconds: int | None = None) -> UUID:
        """Require an explicit operator action to resume a blocked replay."""
        run_id = uuid4()
        row = self._conn.execute(
            """
            UPDATE cortex_harvester_status
            SET
                last_started_at = now(),
                last_run_result = 'replaying',
                active_run_id = %s,
                poll_interval_seconds = %s,
                last_heartbeat_at = now(),
                updated_at = now()
            WHERE status_key = 'default' AND last_run_result = 'blocked'
            RETURNING active_run_id
            """,
            (run_id, poll_interval_seconds),
        ).fetchone()
        if row is None:
            raise RuntimeError("harvester is not blocked")
        self._conn.commit()
        return run_id
