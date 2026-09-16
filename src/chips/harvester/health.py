from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from chips.harvester.storage import IngestedCommitCursor
from chips.harvester.status_repository import HarvesterRunStatus


@dataclass(frozen=True)
class HarvesterHealthThresholds:
    stale_after_seconds: float = 24 * 60 * 60
    active_lease_timeout_seconds: float = 5 * 60


DEFAULT_HARVESTER_HEALTH_THRESHOLDS = HarvesterHealthThresholds()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _health_guidance(
    *,
    has_ingested_truth: bool,
    freshness_status: str,
    liveness_status: str,
    last_error: str | None,
) -> tuple[str, str]:
    if (
        liveness_status == "degraded"
        and last_error is not None
        and last_error.startswith("derived projection rebuild failed:")
    ):
        return ("rebuild_derived_projections", "recoverable")
    if liveness_status == "blocked":
        return ("manual_repair_required", "blocked")
    if liveness_status == "stale":
        return ("manual_repair_required", "blocked")
    if liveness_status == "replaying":
        return ("wait_for_replay_completion", "recoverable")
    if liveness_status == "degraded":
        return ("inspect_last_error_and_replay", "recoverable")
    if freshness_status == "stale" or liveness_status == "stale":
        return ("replay_harvester_truth", "recoverable")
    if not has_ingested_truth:
        if liveness_status == "live":
            return ("ingest_truth", "recoverable")
        return ("bootstrap_harvester", "unknown")
    if liveness_status == "unknown":
        return ("verify_daemon_liveness", "unknown")
    return ("none", "recoverable")


def _replayability(
    *,
    has_ingested_truth: bool,
    liveness_status: str,
) -> dict[str, str]:
    """Describe whether an operator can safely start a new replay now."""
    if not has_ingested_truth:
        return {"status": "unavailable", "reason": "no_ingested_raw_truth"}
    if liveness_status == "replaying":
        return {"status": "in_progress", "reason": "active_replay_lease"}
    if liveness_status == "blocked":
        return {
            "status": "manual_only",
            "reason": "blocked_run_requires_manual_repair",
        }
    return {
        "status": "available",
        "reason": "operator_approved_range_required",
    }


def describe_harvester_health(
    cursor: IngestedCommitCursor | None,
    *,
    run_status: HarvesterRunStatus | None = None,
    now: datetime | None = None,
    thresholds: HarvesterHealthThresholds = DEFAULT_HARVESTER_HEALTH_THRESHOLDS,
) -> dict:
    now = now or _utcnow()
    liveness_status = "unknown"
    liveness_detail = (
        "process liveness cannot be proven until persisted run-state evidence exists"
    )
    consecutive_failures = 0
    last_error = None
    last_started_at = None
    last_finished_at = None
    last_succeeded_at = None
    last_failed_at = None
    last_run_result = None
    poll_interval_seconds = None
    last_heartbeat_at = None
    heartbeat_age_seconds = None

    if run_status is not None:
        consecutive_failures = run_status.consecutive_failures
        last_error = run_status.last_error
        poll_interval_seconds = run_status.poll_interval_seconds
        last_started_at = (
            run_status.last_started_at.isoformat() if run_status.last_started_at else None
        )
        last_finished_at = (
            run_status.last_finished_at.isoformat() if run_status.last_finished_at else None
        )
        last_succeeded_at = (
            run_status.last_succeeded_at.isoformat()
            if run_status.last_succeeded_at
            else None
        )
        last_failed_at = (
            run_status.last_failed_at.isoformat() if run_status.last_failed_at else None
        )
        last_run_result = run_status.last_run_result
        last_heartbeat_at = (
            run_status.last_heartbeat_at.isoformat()
            if run_status.last_heartbeat_at
            else None
        )
        if run_status.last_run_result == "blocked":
            liveness_status = "blocked"
            liveness_detail = "harvester is blocked pending manual repair"
        elif run_status.last_run_result in {"running", "replaying"}:
            if run_status.last_heartbeat_at is None:
                liveness_status = "stale"
                liveness_detail = (
                    "active harvester state has no persisted lease heartbeat; "
                    "manual repair is required before replay"
                )
            else:
                heartbeat_age_seconds = max(
                    (now - run_status.last_heartbeat_at).total_seconds(),
                    0.0,
                )
                lease_is_fresh = (
                    heartbeat_age_seconds <= thresholds.active_lease_timeout_seconds
                )
                if not lease_is_fresh:
                    liveness_status = "stale"
                    liveness_detail = "persisted active lease heartbeat has expired"
                elif run_status.last_run_result == "replaying":
                    liveness_status = "replaying"
                    liveness_detail = "harvester replay/rebuild is in progress"
                else:
                    liveness_status = "live"
                    liveness_detail = "recent persisted active lease heartbeat observed"
        elif run_status.last_run_result == "failed" and (
            run_status.last_succeeded_at is None
            or (
                run_status.last_failed_at is not None
                and run_status.last_failed_at >= run_status.last_succeeded_at
            )
        ):
            liveness_status = "degraded"
            liveness_detail = (
                "derived projection rebuild failed atomically"
                if last_error is not None
                and last_error.startswith("derived projection rebuild failed:")
                else "latest recorded harvester run failed"
            )

    if cursor is None:
        overall_status = liveness_status if liveness_status != "unknown" else "unknown"
        operator_action, recoverability_status = _health_guidance(
            has_ingested_truth=False,
            freshness_status="unknown",
            liveness_status=liveness_status,
            last_error=last_error,
        )
        replayability = _replayability(
            has_ingested_truth=False,
            liveness_status=liveness_status,
        )
        return {
            "status": overall_status,
            "detail": "no ingested harvester truth recorded yet",
            "has_ingested_truth": False,
            "latest_ingested_sha": None,
            "latest_ingested_committed_at": None,
            "truth_age_seconds": None,
            "freshness_status": "unknown",
            "freshness_basis": "latest_ingested_commit.committed_at",
            "liveness_status": liveness_status,
            "liveness_detail": liveness_detail,
            "consecutive_failures": consecutive_failures,
            "last_error": last_error,
            "last_started_at": last_started_at,
            "last_finished_at": last_finished_at,
            "last_succeeded_at": last_succeeded_at,
            "last_failed_at": last_failed_at,
            "last_run_result": last_run_result,
            "poll_interval_seconds": poll_interval_seconds,
            "last_heartbeat_at": last_heartbeat_at,
            "heartbeat_age_seconds": heartbeat_age_seconds,
            "active_lease_timeout_seconds": thresholds.active_lease_timeout_seconds,
            "operator_action": operator_action,
            "recoverability_status": recoverability_status,
            "replayability": replayability,
        }

    committed_at = cursor.committed_at
    age_seconds = max((now - committed_at).total_seconds(), 0.0)
    freshness_status = (
        "stale" if age_seconds >= thresholds.stale_after_seconds else "live"
    )
    overall_status = "degraded" if liveness_status == "degraded" else freshness_status
    if liveness_status in {"replaying", "blocked"}:
        overall_status = liveness_status
    elif liveness_status == "stale":
        overall_status = "stale"
    operator_action, recoverability_status = _health_guidance(
        has_ingested_truth=True,
        freshness_status=freshness_status,
        liveness_status=liveness_status,
        last_error=last_error,
    )
    replayability = _replayability(
        has_ingested_truth=True,
        liveness_status=liveness_status,
    )
    return {
        "status": overall_status,
        "detail": (
            "freshness derived from latest ingested commit timestamp only; "
            "liveness inferred from persisted run-state evidence when available"
        ),
        "has_ingested_truth": True,
        "latest_ingested_sha": cursor.sha,
        "latest_ingested_committed_at": committed_at.isoformat(),
        "truth_age_seconds": age_seconds,
        "freshness_status": freshness_status,
        "freshness_basis": "latest_ingested_commit.committed_at",
        "liveness_status": liveness_status,
        "liveness_detail": liveness_detail,
        "consecutive_failures": consecutive_failures,
        "last_error": last_error,
        "last_started_at": last_started_at,
        "last_finished_at": last_finished_at,
        "last_succeeded_at": last_succeeded_at,
        "last_failed_at": last_failed_at,
        "last_run_result": last_run_result,
        "poll_interval_seconds": poll_interval_seconds,
        "last_heartbeat_at": last_heartbeat_at,
        "heartbeat_age_seconds": heartbeat_age_seconds,
        "active_lease_timeout_seconds": thresholds.active_lease_timeout_seconds,
        "operator_action": operator_action,
        "recoverability_status": recoverability_status,
        "replayability": replayability,
    }
