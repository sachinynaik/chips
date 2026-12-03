from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable, TypeVar


T = TypeVar("T")


@dataclass(frozen=True)
class QueueHealthThresholds:
    pending_age_warn_seconds: float = 24 * 60 * 60
    pending_age_escalate_seconds: float = 3 * 24 * 60 * 60
    review_latency_warn_seconds: float = 24 * 60 * 60
    review_latency_escalate_seconds: float = 3 * 24 * 60 * 60


DEFAULT_QUEUE_HEALTH_THRESHOLDS = QueueHealthThresholds()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _classify_threshold(
    value: float | None,
    *,
    warn_seconds: float,
    escalate_seconds: float,
    missing_status: str,
) -> str:
    if value is None:
        return missing_status
    if value >= escalate_seconds:
        return "escalate"
    if value >= warn_seconds:
        return "warn"
    return "ok"


def summarize_queue(
    rows: Iterable[object],
    *,
    now: datetime | None = None,
    thresholds: QueueHealthThresholds = DEFAULT_QUEUE_HEALTH_THRESHOLDS,
) -> dict:
    rows = list(rows)
    now = now or utcnow()

    pending_rows = [row for row in rows if getattr(row, "status", None) == "pending"]
    reviewed_latencies = [
        max((reviewed_at - created_at).total_seconds(), 0.0)
        for row in rows
        if (created_at := getattr(row, "created_at", None)) is not None
        and (reviewed_at := getattr(row, "reviewed_at", None)) is not None
    ]
    verifier_counts = Counter(
        (getattr(row, "source_verifier_outcome", None) or {}).get("status", "missing")
        for row in rows
    )

    oldest_pending_age_seconds = None
    pending_created_at = [
        created_at
        for row in pending_rows
        if (created_at := getattr(row, "created_at", None)) is not None
    ]
    unageable_pending_count = len(pending_rows) - len(pending_created_at)
    if pending_created_at:
        oldest_created_at = min(
            pending_created_at
        )
        oldest_pending_age_seconds = max(
            (now - oldest_created_at).total_seconds(),
            0.0,
        )

    avg_review_latency_seconds = None
    max_review_latency_seconds = None
    if reviewed_latencies:
        avg_review_latency_seconds = sum(reviewed_latencies) / len(reviewed_latencies)
        max_review_latency_seconds = max(reviewed_latencies)

    pending_age_status = _classify_threshold(
        oldest_pending_age_seconds,
        warn_seconds=thresholds.pending_age_warn_seconds,
        escalate_seconds=thresholds.pending_age_escalate_seconds,
        missing_status="unknown" if pending_rows else "ok",
    )
    if unageable_pending_count and pending_age_status == "ok":
        pending_age_status = "unknown"
    review_latency_status = _classify_threshold(
        max_review_latency_seconds,
        warn_seconds=thresholds.review_latency_warn_seconds,
        escalate_seconds=thresholds.review_latency_escalate_seconds,
        missing_status="ok",
    )
    escalation_reasons: list[str] = []
    if pending_age_status == "escalate":
        escalation_reasons.append("pending_age_breach")
    if review_latency_status == "escalate":
        escalation_reasons.append("review_latency_breach")
    overall_status = "escalate" if escalation_reasons else "warn" if (
        pending_age_status in {"warn", "unknown"}
        or review_latency_status in {"warn", "unknown"}
    ) else "ok"

    return {
        "total_count": len(rows),
        "pending_count": len(pending_rows),
        "unageable_pending_count": unageable_pending_count,
        "oldest_pending_age_seconds": oldest_pending_age_seconds,
        "avg_review_latency_seconds": avg_review_latency_seconds,
        "max_review_latency_seconds": max_review_latency_seconds,
        "verifier_status_counts": dict(sorted(verifier_counts.items())),
        "pending_age_status": pending_age_status,
        "review_latency_status": review_latency_status,
        "overall_status": overall_status,
        "requires_escalation": bool(escalation_reasons),
        "escalation_reasons": escalation_reasons,
        "thresholds_seconds": {
            "pending_age_warn": thresholds.pending_age_warn_seconds,
            "pending_age_escalate": thresholds.pending_age_escalate_seconds,
            "review_latency_warn": thresholds.review_latency_warn_seconds,
            "review_latency_escalate": thresholds.review_latency_escalate_seconds,
        },
    }


def summarize_readiness(
    rows: Iterable[object],
    *,
    classifier: Callable[[object], str],
    pending_only: bool = True,
) -> dict[str, int]:
    relevant_rows = [
        row
        for row in rows
        if not pending_only or getattr(row, "status", None) == "pending"
    ]
    counts = Counter(classifier(row) for row in relevant_rows)
    return dict(sorted(counts.items()))


def summarize_actionability(readiness_summary: dict[str, int]) -> dict[str, int]:
    actionable_pending_count = readiness_summary.get("ready", 0)
    judgment_pending_count = readiness_summary.get("hold", 0)
    blocked_pending_count = sum(
        count
        for status, count in readiness_summary.items()
        if status not in {"ready", "hold"}
    )
    return {
        "actionable_pending_count": actionable_pending_count,
        "judgment_pending_count": judgment_pending_count,
        "blocked_pending_count": blocked_pending_count,
    }


def summarize_workflow_budget(
    *,
    queue_summary: dict,
    actionability_summary: dict[str, int],
) -> dict[str, object]:
    thresholds = queue_summary.get("thresholds_seconds", {})
    over_budget_reasons: list[str] = []
    pending_age_status = queue_summary.get("pending_age_status", "ok")
    review_latency_status = queue_summary.get("review_latency_status", "ok")
    if pending_age_status != "ok":
        over_budget_reasons.append(f"pending_age_{pending_age_status}")
    if review_latency_status != "ok":
        over_budget_reasons.append(f"review_latency_{review_latency_status}")

    return {
        "target_pending_age_seconds": thresholds.get("pending_age_warn"),
        "target_review_latency_seconds": thresholds.get("review_latency_warn"),
        "within_budget": not over_budget_reasons,
        "over_budget_reasons": over_budget_reasons,
        "pending_actionable_count": actionability_summary.get("actionable_pending_count", 0),
        "pending_judgment_count": actionability_summary.get("judgment_pending_count", 0),
        "pending_blocked_count": actionability_summary.get("blocked_pending_count", 0),
    }


def summarize_triage(
    *,
    queue_summary: dict,
    actionability_summary: dict[str, int],
) -> dict[str, object]:
    if queue_summary.get("requires_escalation"):
        recommendation = "escalate_now"
        rationale = list(queue_summary.get("escalation_reasons", []))
    elif actionability_summary.get("actionable_pending_count", 0) > 0:
        recommendation = "process_actionable"
        rationale = ["actionable_pending_backlog"]
    elif actionability_summary.get("judgment_pending_count", 0) > 0:
        recommendation = "needs_operator_judgment"
        rationale = ["judgment_pending_backlog"]
    elif actionability_summary.get("blocked_pending_count", 0) > 0:
        recommendation = "blocked_pending_backlog"
        rationale = ["blocked_pending_backlog"]
    else:
        recommendation = "idle"
        rationale = []
    return {
        "recommendation": recommendation,
        "rationale": rationale,
    }


def prioritize_constraint_candidates(rows: Iterable[object]) -> list[object]:
    priority = {"bad": 0, "unknown": 1, "missing": 1, "good": 2}
    return sorted(
        rows,
        key=lambda row: (
            priority.get(
                (getattr(row, "source_verifier_outcome", None) or {}).get(
                    "status", "missing"
                ),
                3,
            ),
            getattr(row, "created_at", None) or datetime.max.replace(tzinfo=timezone.utc),
            str(getattr(row, "id", "")),
        ),
    )


def classify_candidate_promotion_readiness(row: object) -> str:
    verifier_status = (getattr(row, "source_verifier_outcome", None) or {}).get(
        "status", "missing"
    )
    if verifier_status == "bad":
        return "ready"
    if verifier_status == "good":
        return "do_not_promote"
    return "hold"


def prioritize_retire_suggestions(rows: Iterable[T]) -> list[T]:
    priority = {"good": 0, "unknown": 1, "missing": 1, "bad": 2}
    return sorted(
        rows,
        key=lambda row: (
            priority.get(
                (getattr(row, "source_verifier_outcome", None) or {}).get(
                    "status", "missing"
                ),
                3,
            ),
            getattr(row, "created_at", None) or datetime.max.replace(tzinfo=timezone.utc),
            str(getattr(row, "id", "")),
        ),
    )


def classify_retire_readiness(row: object) -> str:
    verifier_status = (getattr(row, "source_verifier_outcome", None) or {}).get(
        "status", "missing"
    )
    if verifier_status == "good":
        return "ready"
    if verifier_status == "bad":
        return "do_not_retire"
    return "hold"
