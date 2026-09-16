from __future__ import annotations

from datetime import datetime, timedelta, timezone

from chips.harvester.health import HarvesterHealthThresholds
from chips.harvester.storage import IngestedCommitCursor
from chips.harvester.status_repository import HarvesterRunStatus


def test_describe_harvester_health_returns_unknown_when_no_truth_exists():
    from chips.harvester.health import describe_harvester_health

    result = describe_harvester_health(None)

    assert result["status"] == "unknown"
    assert result["has_ingested_truth"] is False
    assert result["latest_ingested_sha"] is None
    assert result["liveness_status"] == "unknown"
    assert result["operator_action"] == "bootstrap_harvester"
    assert result["recoverability_status"] == "unknown"
    assert result["replayability"] == {
        "status": "unavailable",
        "reason": "no_ingested_raw_truth",
    }
    assert result["freshness_basis"] == "latest_ingested_commit.committed_at"


def test_describe_harvester_health_reports_degraded_without_truth_when_run_failed():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=1),
        last_finished_at=now - timedelta(minutes=1),
        last_succeeded_at=None,
        last_failed_at=now - timedelta(minutes=1),
        consecutive_failures=1,
        last_error="git unavailable",
        last_run_result="failed",
        poll_interval_seconds=60,
        updated_at=now - timedelta(minutes=1),
    )

    result = describe_harvester_health(None, run_status=run_status, now=now)

    assert result["status"] == "degraded"
    assert result["has_ingested_truth"] is False
    assert result["liveness_status"] == "degraded"
    assert result["operator_action"] == "inspect_last_error_and_replay"
    assert result["recoverability_status"] == "recoverable"
    assert result["last_error"] == "git unavailable"


def test_describe_harvester_health_surfaces_projection_rebuild_failure_action():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=1),
        last_finished_at=now - timedelta(minutes=1),
        last_succeeded_at=None,
        last_failed_at=now - timedelta(minutes=1),
        consecutive_failures=1,
        last_error="derived projection rebuild failed: RuntimeError: pair failure",
        last_run_result="failed",
        poll_interval_seconds=None,
        updated_at=now - timedelta(minutes=1),
    )

    result = describe_harvester_health(None, run_status=run_status, now=now)

    assert result["status"] == "degraded"
    assert result["operator_action"] == "rebuild_derived_projections"
    assert result["recoverability_status"] == "recoverable"
    assert result["liveness_detail"] == "derived projection rebuild failed atomically"


def test_describe_harvester_health_reports_live_without_truth_when_recent_heartbeat_exists():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=1),
        last_finished_at=None,
        last_succeeded_at=None,
        last_failed_at=None,
        consecutive_failures=0,
        last_error=None,
        last_run_result="running",
        poll_interval_seconds=60,
        updated_at=now - timedelta(minutes=1),
        last_heartbeat_at=now - timedelta(minutes=1),
    )

    result = describe_harvester_health(None, run_status=run_status, now=now)

    assert result["status"] == "live"
    assert result["has_ingested_truth"] is False
    assert result["liveness_status"] == "live"
    assert (
        result["liveness_detail"] == "recent persisted active lease heartbeat observed"
    )
    assert result["operator_action"] == "ingest_truth"
    assert result["recoverability_status"] == "recoverable"


def test_describe_harvester_health_reports_recent_truth_but_unknown_liveness():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(minutes=10),
    )

    result = describe_harvester_health(cursor, now=now)

    assert result["status"] == "live"
    assert result["has_ingested_truth"] is True
    assert result["latest_ingested_sha"] == "abc123"
    assert result["freshness_status"] == "live"
    assert result["truth_age_seconds"] == 600.0
    assert result["liveness_status"] == "unknown"
    assert (
        result["detail"]
        == "freshness derived from latest ingested commit timestamp only; "
        "liveness inferred from persisted run-state evidence when available"
    )
    assert result["operator_action"] == "verify_daemon_liveness"
    assert result["recoverability_status"] == "unknown"


def test_describe_harvester_health_reports_stale_truth_from_commit_age():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(days=2),
    )

    result = describe_harvester_health(
        cursor,
        now=now,
        thresholds=HarvesterHealthThresholds(stale_after_seconds=3600),
    )

    assert result["status"] == "stale"
    assert result["freshness_status"] == "stale"
    assert result["latest_ingested_sha"] == "abc123"
    assert result["truth_age_seconds"] == 172800.0


def test_describe_harvester_health_reports_replaying_status_and_wait_action():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(minutes=10),
    )
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=1),
        last_finished_at=None,
        last_succeeded_at=now - timedelta(hours=1),
        last_failed_at=None,
        consecutive_failures=0,
        last_error=None,
        last_run_result="replaying",
        poll_interval_seconds=60,
        updated_at=now - timedelta(seconds=30),
        last_heartbeat_at=now - timedelta(seconds=30),
    )

    result = describe_harvester_health(cursor, run_status=run_status, now=now)

    assert result["status"] == "replaying"
    assert result["liveness_status"] == "replaying"
    assert result["operator_action"] == "wait_for_replay_completion"
    assert result["recoverability_status"] == "recoverable"
    assert result["replayability"] == {
        "status": "in_progress",
        "reason": "active_replay_lease",
    }


def test_describe_harvester_health_reports_stale_when_replay_heartbeat_is_old():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(minutes=10),
    )
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=30),
        last_finished_at=None,
        last_succeeded_at=now - timedelta(hours=1),
        last_failed_at=None,
        consecutive_failures=0,
        last_error=None,
        last_run_result="replaying",
        poll_interval_seconds=60,
        updated_at=now - timedelta(minutes=10),
        last_heartbeat_at=now - timedelta(minutes=10),
    )

    result = describe_harvester_health(cursor, run_status=run_status, now=now)

    assert result["status"] == "stale"
    assert result["liveness_status"] == "stale"
    assert result["last_run_result"] == "replaying"
    assert result["operator_action"] == "manual_repair_required"


def test_describe_harvester_health_reports_blocked_status_and_manual_repair_action():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(minutes=10),
    )
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=5),
        last_finished_at=now - timedelta(minutes=4),
        last_succeeded_at=now - timedelta(hours=1),
        last_failed_at=None,
        consecutive_failures=0,
        last_error="manual repair required",
        last_run_result="blocked",
        poll_interval_seconds=60,
        updated_at=now - timedelta(minutes=4),
    )

    result = describe_harvester_health(cursor, run_status=run_status, now=now)

    assert result["status"] == "blocked"
    assert result["liveness_status"] == "blocked"
    assert result["operator_action"] == "manual_repair_required"
    assert result["recoverability_status"] == "blocked"
    assert result["replayability"] == {
        "status": "manual_only",
        "reason": "blocked_run_requires_manual_repair",
    }


def test_describe_harvester_health_reports_replay_needed_when_truth_is_stale():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(days=2),
    )

    result = describe_harvester_health(
        cursor,
        now=now,
        thresholds=HarvesterHealthThresholds(stale_after_seconds=3600),
    )

    assert result["status"] == "stale"
    assert result["operator_action"] == "replay_harvester_truth"
    assert result["recoverability_status"] == "recoverable"
    assert result["replayability"] == {
        "status": "available",
        "reason": "operator_approved_range_required",
    }


def test_get_harvester_health_surfaces_truth_cursor_from_store(monkeypatch):
    from chips.mcp.tools import health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)

    class _FakeStore:
        def latest_ingested_commit_cursor(self):
            return IngestedCommitCursor(
                sha="sha-last",
                committed_at=now - timedelta(minutes=5),
            )

    class _FakeStatusRepo:
        def get(self):
            return None

    monkeypatch.setattr(health, "PostgresHarvesterStore", lambda conn: _FakeStore())
    monkeypatch.setattr(health, "HarvesterStatusRepository", lambda conn: _FakeStatusRepo())
    monkeypatch.setattr(health, "_utcnow", lambda: now)

    result = health.get_harvester_health(object())

    assert result["generated_at"] == now.isoformat()
    assert result["harvester"]["status"] == "live"
    assert result["harvester"]["latest_ingested_sha"] == "sha-last"
    assert result["harvester"]["liveness_status"] == "unknown"
    assert result["harvester"]["operator_action"] == "verify_daemon_liveness"
    assert result["harvester"]["recoverability_status"] == "unknown"


def test_get_harvester_health_surfaces_degraded_status_from_run_state(monkeypatch):
    from chips.mcp.tools import health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)

    class _FakeStore:
        def latest_ingested_commit_cursor(self):
            return IngestedCommitCursor(
                sha="sha-last",
                committed_at=now - timedelta(minutes=5),
            )

    class _FakeStatusRepo:
        def get(self):
            return HarvesterRunStatus(
                last_started_at=now - timedelta(minutes=1),
                last_finished_at=now - timedelta(minutes=1),
                last_succeeded_at=None,
                last_failed_at=now - timedelta(minutes=1),
                consecutive_failures=2,
                last_error="boom",
                last_run_result="failed",
                poll_interval_seconds=60,
                updated_at=now - timedelta(minutes=1),
            )

    monkeypatch.setattr(health, "PostgresHarvesterStore", lambda conn: _FakeStore())
    monkeypatch.setattr(health, "HarvesterStatusRepository", lambda conn: _FakeStatusRepo())
    monkeypatch.setattr(health, "_utcnow", lambda: now)

    result = health.get_harvester_health(object())

    assert result["harvester"]["status"] == "degraded"
    assert result["harvester"]["liveness_status"] == "degraded"
    assert result["harvester"]["consecutive_failures"] == 2
    assert result["harvester"]["last_error"] == "boom"
    assert result["harvester"]["operator_action"] == "inspect_last_error_and_replay"
    assert result["harvester"]["recoverability_status"] == "recoverable"


def test_describe_harvester_health_reports_degraded_when_latest_run_failed():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(minutes=10),
    )
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=1),
        last_finished_at=now - timedelta(minutes=1),
        last_succeeded_at=None,
        last_failed_at=now - timedelta(minutes=1),
        consecutive_failures=3,
        last_error="embedder refused connection",
        last_run_result="failed",
        poll_interval_seconds=60,
        updated_at=now - timedelta(minutes=1),
    )

    result = describe_harvester_health(cursor, run_status=run_status, now=now)

    assert result["status"] == "degraded"
    assert result["freshness_status"] == "live"
    assert result["liveness_status"] == "degraded"
    assert result["consecutive_failures"] == 3
    assert result["last_error"] == "embedder refused connection"


def test_describe_harvester_health_does_not_stay_degraded_after_newer_success():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(minutes=10),
    )
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=1),
        last_finished_at=now - timedelta(minutes=1),
        last_succeeded_at=now - timedelta(minutes=1),
        last_failed_at=now - timedelta(minutes=2),
        consecutive_failures=0,
        last_error=None,
        last_run_result="succeeded",
        poll_interval_seconds=60,
        updated_at=now - timedelta(minutes=1),
    )

    result = describe_harvester_health(cursor, run_status=run_status, now=now)

    assert result["status"] == "live"
    assert result["liveness_status"] == "unknown"
    assert result["consecutive_failures"] == 0
    assert result["last_error"] is None


def test_describe_harvester_health_reports_stale_liveness_when_run_status_is_old():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(minutes=10),
    )
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=10),
        last_finished_at=now - timedelta(minutes=10),
        last_succeeded_at=now - timedelta(minutes=10),
        last_failed_at=None,
        consecutive_failures=0,
        last_error=None,
        last_run_result="succeeded",
        poll_interval_seconds=60,
        updated_at=now - timedelta(minutes=10),
    )

    result = describe_harvester_health(cursor, run_status=run_status, now=now)

    assert result["status"] == "live"
    assert result["freshness_status"] == "live"
    assert result["liveness_status"] == "unknown"


def test_describe_harvester_health_fences_active_state_without_a_heartbeat():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(minutes=10),
    )
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=1),
        last_finished_at=None,
        last_succeeded_at=None,
        last_failed_at=None,
        consecutive_failures=0,
        last_error=None,
        last_run_result="running",
        poll_interval_seconds=60,
        updated_at=now,
        active_run_id=None,
        last_heartbeat_at=None,
    )

    result = describe_harvester_health(cursor, run_status=run_status, now=now)

    assert result["status"] == "stale"
    assert result["liveness_status"] == "stale"
    assert result["operator_action"] == "manual_repair_required"
    assert result["recoverability_status"] == "blocked"
    assert result["last_heartbeat_at"] is None
    assert result["heartbeat_age_seconds"] is None


def test_describe_harvester_health_uses_active_lease_timeout_not_poll_interval():
    from chips.harvester.health import describe_harvester_health

    now = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
    cursor = IngestedCommitCursor(
        sha="abc123",
        committed_at=now - timedelta(minutes=10),
    )
    run_status = HarvesterRunStatus(
        last_started_at=now - timedelta(minutes=10),
        last_finished_at=None,
        last_succeeded_at=None,
        last_failed_at=None,
        consecutive_failures=0,
        last_error=None,
        last_run_result="running",
        poll_interval_seconds=1,
        updated_at=now - timedelta(minutes=10),
        active_run_id=None,
        last_heartbeat_at=now - timedelta(seconds=240),
    )

    result = describe_harvester_health(
        cursor,
        run_status=run_status,
        now=now,
        thresholds=HarvesterHealthThresholds(
            stale_after_seconds=3600,
            active_lease_timeout_seconds=300,
        ),
    )

    assert result["liveness_status"] == "live"
    assert result["heartbeat_age_seconds"] == 240.0
    assert result["active_lease_timeout_seconds"] == 300
