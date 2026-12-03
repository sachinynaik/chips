from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from chips.compiler.models import (
    QueuedConstraintCandidate,
    QueuedConstraintRetireSuggestion,
)
from chips.mcp.tools.constraints import get_retire_suggestions
from chips.mcp.tools.hypotheses import get_constraint_candidates
from chips.mcp.tools import review_queue as review_queue_tools

T0 = datetime(2026, 8, 8, 12, 0, tzinfo=timezone.utc)


def test_get_constraint_candidates_prioritizes_bad_verifier_outcomes_and_reports_pending_queue_summary(
    monkeypatch,
):
    older_good = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="older good",
        mechanism="good path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="good",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=T0 - timedelta(minutes=10),
        source_verifier_outcome={"status": "good", "reason": "stable_through_window"},
    )
    newer_bad = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="newer bad",
        mechanism="bad path",
        cited_evidence=["mem:2"],
        source_brief_id=uuid4(),
        source_hypothesis_id="bad",
        proposed_kind="known_issue",
        proposed_target={"path": "src/auth.py"},
        status="pending",
        created_at=T0 - timedelta(minutes=5),
        source_verifier_outcome={
            "status": "bad",
            "reason": "reverted_or_hotfixed_within_window",
        },
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [older_good, newer_bad]

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses._utcnow", lambda: T0)

    result = get_constraint_candidates(object(), tenant_id="tenant-x")

    assert [c["source_hypothesis_id"] for c in result["candidates"]] == ["bad", "good"]
    assert result["queue_summary"] == {
        "total_count": 2,
        "pending_count": 2,
        "unageable_pending_count": 0,
        "oldest_pending_age_seconds": 600.0,
        "avg_review_latency_seconds": None,
        "max_review_latency_seconds": None,
        "verifier_status_counts": {"bad": 1, "good": 1},
        "pending_age_status": "ok",
        "review_latency_status": "ok",
        "overall_status": "ok",
        "requires_escalation": False,
        "escalation_reasons": [],
        "thresholds_seconds": {
            "pending_age_warn": 86400,
            "pending_age_escalate": 259200,
            "review_latency_warn": 86400,
            "review_latency_escalate": 259200,
        },
    }
    assert result["readiness_summary"] == {
        "do_not_promote": 1,
        "ready": 1,
    }
    assert result["actionability_summary"] == {
        "actionable_pending_count": 1,
        "judgment_pending_count": 0,
        "blocked_pending_count": 1,
    }
    assert result["workflow_budget_summary"] == {
        "target_pending_age_seconds": 86400,
        "target_review_latency_seconds": 86400,
        "within_budget": True,
        "over_budget_reasons": [],
        "pending_actionable_count": 1,
        "pending_judgment_count": 0,
        "pending_blocked_count": 1,
    }
    assert result["triage_summary"] == {
        "recommendation": "process_actionable",
        "rationale": ["actionable_pending_backlog"],
    }
    assert [c["promotion_readiness"] for c in result["candidates"]] == [
        "ready",
        "do_not_promote",
    ]


def test_get_constraint_candidates_reports_review_latency_for_reviewed_rows(monkeypatch):
    reviewed = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="reviewed",
        mechanism="reviewed path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="reviewed",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="dismissed",
        created_at=T0 - timedelta(minutes=10),
        reviewed_at=T0 - timedelta(minutes=4),
        source_verifier_outcome={"status": "unknown", "reason": "no_outcome_files"},
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [reviewed]

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses._utcnow", lambda: T0)

    result = get_constraint_candidates(
        object(),
        tenant_id="tenant-x",
        status="dismissed",
    )

    assert result["queue_summary"] == {
        "total_count": 1,
        "pending_count": 0,
        "unageable_pending_count": 0,
        "oldest_pending_age_seconds": None,
        "avg_review_latency_seconds": 360.0,
        "max_review_latency_seconds": 360.0,
        "verifier_status_counts": {"unknown": 1},
        "pending_age_status": "ok",
        "review_latency_status": "ok",
        "overall_status": "ok",
        "requires_escalation": False,
        "escalation_reasons": [],
        "thresholds_seconds": {
            "pending_age_warn": 86400,
            "pending_age_escalate": 259200,
            "review_latency_warn": 86400,
            "review_latency_escalate": 259200,
        },
    }
    assert result["readiness_summary"] == {}
    assert result["actionability_summary"] == {
        "actionable_pending_count": 0,
        "judgment_pending_count": 0,
        "blocked_pending_count": 0,
    }
    assert result["workflow_budget_summary"] == {
        "target_pending_age_seconds": 86400,
        "target_review_latency_seconds": 86400,
        "within_budget": True,
        "over_budget_reasons": [],
        "pending_actionable_count": 0,
        "pending_judgment_count": 0,
        "pending_blocked_count": 0,
    }
    assert result["triage_summary"] == {
        "recommendation": "idle",
        "rationale": [],
    }


def test_get_constraint_candidates_handles_pending_rows_without_created_at(monkeypatch):
    pending = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="pending",
        mechanism="pending path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="pending",
        proposed_kind="known_issue",
        proposed_target={},
        status="pending",
        created_at=None,
        source_verifier_outcome=None,
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [pending]

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses._utcnow", lambda: T0)

    result = get_constraint_candidates(object(), tenant_id="tenant-x")

    assert result["queue_summary"] == {
        "total_count": 1,
        "pending_count": 1,
        "unageable_pending_count": 1,
        "oldest_pending_age_seconds": None,
        "avg_review_latency_seconds": None,
        "max_review_latency_seconds": None,
        "verifier_status_counts": {"missing": 1},
        "pending_age_status": "unknown",
        "review_latency_status": "ok",
        "overall_status": "warn",
        "requires_escalation": False,
        "escalation_reasons": [],
        "thresholds_seconds": {
            "pending_age_warn": 86400,
            "pending_age_escalate": 259200,
            "review_latency_warn": 86400,
            "review_latency_escalate": 259200,
        },
    }
    assert result["readiness_summary"] == {"hold": 1}
    assert result["actionability_summary"] == {
        "actionable_pending_count": 0,
        "judgment_pending_count": 1,
        "blocked_pending_count": 0,
    }
    assert result["workflow_budget_summary"] == {
        "target_pending_age_seconds": 86400,
        "target_review_latency_seconds": 86400,
        "within_budget": False,
        "over_budget_reasons": ["pending_age_unknown"],
        "pending_actionable_count": 0,
        "pending_judgment_count": 1,
        "pending_blocked_count": 0,
    }
    assert result["triage_summary"] == {
        "recommendation": "needs_operator_judgment",
        "rationale": ["judgment_pending_backlog"],
    }


def test_get_retire_suggestions_prioritizes_good_verifier_outcomes_and_reports_pending_queue_summary(
    monkeypatch,
):
    older_bad = QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id=str(uuid4()),
        status="pending",
        created_at=T0 - timedelta(minutes=15),
        constraint_kind="known_issue",
        constraint_text="avoid old auth path",
        constraint_target={"path": "src/auth.py"},
        source_verifier_outcome={
            "status": "bad",
            "reason": "reverted_or_hotfixed_within_window",
        },
    )
    newer_good = QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id=str(uuid4()),
        status="pending",
        created_at=T0 - timedelta(minutes=7),
        constraint_kind="known_issue",
        constraint_text="retire stale warning",
        constraint_target={"path": "src/pay.py"},
        source_verifier_outcome={"status": "good", "reason": "stable_through_window"},
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [older_bad, newer_good]

    monkeypatch.setattr(
        "chips.mcp.tools.constraints.ConstraintRetireSuggestionRepository", FakeRepo
    )
    monkeypatch.setattr("chips.mcp.tools.constraints._utcnow", lambda: T0)

    result = get_retire_suggestions(object(), tenant_id="tenant-x")

    assert [s["constraint_text"] for s in result["suggestions"]] == [
        "retire stale warning",
        "avoid old auth path",
    ]
    assert result["queue_summary"] == {
        "total_count": 2,
        "pending_count": 2,
        "unageable_pending_count": 0,
        "oldest_pending_age_seconds": 900.0,
        "avg_review_latency_seconds": None,
        "max_review_latency_seconds": None,
        "verifier_status_counts": {"bad": 1, "good": 1},
        "pending_age_status": "ok",
        "review_latency_status": "ok",
        "overall_status": "ok",
        "requires_escalation": False,
        "escalation_reasons": [],
        "thresholds_seconds": {
            "pending_age_warn": 86400,
            "pending_age_escalate": 259200,
            "review_latency_warn": 86400,
            "review_latency_escalate": 259200,
        },
    }
    assert result["readiness_summary"] == {
        "do_not_retire": 1,
        "ready": 1,
    }
    assert result["actionability_summary"] == {
        "actionable_pending_count": 1,
        "judgment_pending_count": 0,
        "blocked_pending_count": 1,
    }
    assert result["workflow_budget_summary"] == {
        "target_pending_age_seconds": 86400,
        "target_review_latency_seconds": 86400,
        "within_budget": True,
        "over_budget_reasons": [],
        "pending_actionable_count": 1,
        "pending_judgment_count": 0,
        "pending_blocked_count": 1,
    }
    assert result["triage_summary"] == {
        "recommendation": "process_actionable",
        "rationale": ["actionable_pending_backlog"],
    }
    assert [s["retire_readiness"] for s in result["suggestions"]] == [
        "ready",
        "do_not_retire",
    ]


def test_get_retire_suggestions_clamps_negative_review_latency_and_reports_review_summary(
    monkeypatch,
):
    reviewed = QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id=str(uuid4()),
        status="retired",
        created_at=T0 - timedelta(minutes=2),
        reviewed_at=T0 - timedelta(minutes=5),
        constraint_kind="known_issue",
        constraint_text="retire stale warning",
        constraint_target={"path": "src/pay.py"},
        source_verifier_outcome={"status": "good", "reason": "stable_through_window"},
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [reviewed]

    monkeypatch.setattr(
        "chips.mcp.tools.constraints.ConstraintRetireSuggestionRepository", FakeRepo
    )
    monkeypatch.setattr("chips.mcp.tools.constraints._utcnow", lambda: T0)

    result = get_retire_suggestions(
        object(),
        tenant_id="tenant-x",
        status="retired",
    )

    assert result["queue_summary"] == {
        "total_count": 1,
        "pending_count": 0,
        "unageable_pending_count": 0,
        "oldest_pending_age_seconds": None,
        "avg_review_latency_seconds": 0.0,
        "max_review_latency_seconds": 0.0,
        "verifier_status_counts": {"good": 1},
        "pending_age_status": "ok",
        "review_latency_status": "ok",
        "overall_status": "ok",
        "requires_escalation": False,
        "escalation_reasons": [],
        "thresholds_seconds": {
            "pending_age_warn": 86400,
            "pending_age_escalate": 259200,
            "review_latency_warn": 86400,
            "review_latency_escalate": 259200,
        },
    }
    assert result["readiness_summary"] == {}
    assert result["actionability_summary"] == {
        "actionable_pending_count": 0,
        "judgment_pending_count": 0,
        "blocked_pending_count": 0,
    }
    assert result["workflow_budget_summary"] == {
        "target_pending_age_seconds": 86400,
        "target_review_latency_seconds": 86400,
        "within_budget": True,
        "over_budget_reasons": [],
        "pending_actionable_count": 0,
        "pending_judgment_count": 0,
        "pending_blocked_count": 0,
    }
    assert result["triage_summary"] == {
        "recommendation": "idle",
        "rationale": [],
    }
    assert result["suggestions"][0]["retire_readiness"] == "ready"


def test_get_constraint_candidates_reports_escalation_when_pending_age_breaches_threshold(
    monkeypatch,
):
    aged = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="aged",
        mechanism="aged path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="aged",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=T0 - timedelta(days=4),
        source_verifier_outcome={"status": "bad", "reason": "stable"},
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [aged]

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses._utcnow", lambda: T0)

    result = get_constraint_candidates(object(), tenant_id="tenant-x")

    assert result["queue_summary"]["pending_age_status"] == "escalate"
    assert result["queue_summary"]["overall_status"] == "escalate"
    assert result["queue_summary"]["requires_escalation"] is True
    assert result["queue_summary"]["escalation_reasons"] == ["pending_age_breach"]
    assert result["triage_summary"] == {
        "recommendation": "escalate_now",
        "rationale": ["pending_age_breach"],
    }


def test_get_constraint_candidates_warns_when_some_pending_rows_cannot_be_aged(
    monkeypatch,
):
    aged = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="aged",
        mechanism="aged path",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="aged",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py"},
        status="pending",
        created_at=T0 - timedelta(minutes=30),
        source_verifier_outcome={"status": "bad", "reason": "stable"},
    )
    missing = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="missing",
        mechanism="missing path",
        cited_evidence=["mem:2"],
        source_brief_id=uuid4(),
        source_hypothesis_id="missing",
        proposed_kind="known_issue",
        proposed_target={"path": "src/auth.py"},
        status="pending",
        created_at=None,
        source_verifier_outcome=None,
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [aged, missing]

    monkeypatch.setattr("chips.mcp.tools.hypotheses.ConstraintCandidateRepository", FakeRepo)
    monkeypatch.setattr("chips.mcp.tools.hypotheses._utcnow", lambda: T0)

    result = get_constraint_candidates(object(), tenant_id="tenant-x")

    assert result["queue_summary"]["unageable_pending_count"] == 1
    assert result["queue_summary"]["pending_age_status"] == "unknown"
    assert result["queue_summary"]["overall_status"] == "warn"
    assert result["queue_summary"]["requires_escalation"] is False


def test_get_retire_suggestions_reports_warning_when_review_latency_breaches_warn_threshold(
    monkeypatch,
):
    reviewed = QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id=str(uuid4()),
        status="retired",
        created_at=T0 - timedelta(days=2),
        reviewed_at=T0,
        constraint_kind="known_issue",
        constraint_text="retire stale warning",
        constraint_target={"path": "src/pay.py"},
        source_verifier_outcome={"status": "good", "reason": "stable_through_window"},
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [reviewed]

    monkeypatch.setattr(
        "chips.mcp.tools.constraints.ConstraintRetireSuggestionRepository", FakeRepo
    )
    monkeypatch.setattr("chips.mcp.tools.constraints._utcnow", lambda: T0)

    result = get_retire_suggestions(object(), tenant_id="tenant-x", status="retired")

    assert result["queue_summary"]["review_latency_status"] == "warn"
    assert result["queue_summary"]["overall_status"] == "warn"
    assert result["queue_summary"]["requires_escalation"] is False
    assert result["queue_summary"]["escalation_reasons"] == []
    assert result["triage_summary"] == {
        "recommendation": "idle",
        "rationale": [],
    }


def test_get_retire_suggestions_reports_escalation_when_review_latency_breaches_escalate_threshold(
    monkeypatch,
):
    reviewed = QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id=str(uuid4()),
        status="retired",
        created_at=T0 - timedelta(days=5),
        reviewed_at=T0,
        constraint_kind="known_issue",
        constraint_text="retire stale warning",
        constraint_target={"path": "src/pay.py"},
        source_verifier_outcome={"status": "good", "reason": "stable_through_window"},
    )

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [reviewed]

    monkeypatch.setattr(
        "chips.mcp.tools.constraints.ConstraintRetireSuggestionRepository", FakeRepo
    )
    monkeypatch.setattr("chips.mcp.tools.constraints._utcnow", lambda: T0)

    result = get_retire_suggestions(object(), tenant_id="tenant-x", status="retired")

    assert result["queue_summary"]["review_latency_status"] == "escalate"
    assert result["queue_summary"]["overall_status"] == "escalate"
    assert result["queue_summary"]["requires_escalation"] is True
    assert result["queue_summary"]["escalation_reasons"] == ["review_latency_breach"]
    assert result["triage_summary"] == {
        "recommendation": "escalate_now",
        "rationale": ["review_latency_breach"],
    }


def test_classify_retire_readiness_marks_unknown_or_missing_verifier_rows_hold():
    unknown = QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id="h1",
        status="pending",
        created_at=T0,
        constraint_kind="known_issue",
        constraint_text="unknown",
        constraint_target={},
        source_verifier_outcome={"status": "unknown", "reason": "no_outcome_files"},
    )
    missing = QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id="h2",
        status="pending",
        created_at=T0,
        constraint_kind="known_issue",
        constraint_text="missing",
        constraint_target={},
        source_verifier_outcome=None,
    )

    assert review_queue_tools.classify_retire_readiness(unknown) == "hold"
    assert review_queue_tools.classify_retire_readiness(missing) == "hold"


def test_classify_candidate_promotion_readiness_maps_verifier_outcomes():
    bad = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="bad",
        mechanism="bad",
        cited_evidence=[],
        source_brief_id=uuid4(),
        source_hypothesis_id="bad",
        proposed_kind="known_issue",
        source_verifier_outcome={"status": "bad", "reason": "reverted"},
    )
    good = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="good",
        mechanism="good",
        cited_evidence=[],
        source_brief_id=uuid4(),
        source_hypothesis_id="good",
        proposed_kind="known_issue",
        source_verifier_outcome={"status": "good", "reason": "stable"},
    )
    unknown = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="unknown",
        mechanism="unknown",
        cited_evidence=[],
        source_brief_id=uuid4(),
        source_hypothesis_id="unknown",
        proposed_kind="known_issue",
        source_verifier_outcome={"status": "unknown", "reason": "no_outcome_files"},
    )
    missing = QueuedConstraintCandidate(
        id=uuid4(),
        tenant_id="tenant-x",
        scope="checkout",
        claim="missing",
        mechanism="missing",
        cited_evidence=[],
        source_brief_id=uuid4(),
        source_hypothesis_id="missing",
        proposed_kind="known_issue",
        source_verifier_outcome=None,
    )

    assert review_queue_tools.classify_candidate_promotion_readiness(bad) == "ready"
    assert (
        review_queue_tools.classify_candidate_promotion_readiness(good)
        == "do_not_promote"
    )
    assert review_queue_tools.classify_candidate_promotion_readiness(unknown) == "hold"
    assert review_queue_tools.classify_candidate_promotion_readiness(missing) == "hold"


def test_summarize_triage_reports_blocked_backlog_when_no_actionable_or_judgment_items():
    queue_summary = {
        "requires_escalation": False,
        "escalation_reasons": [],
    }
    actionability_summary = {
        "actionable_pending_count": 0,
        "judgment_pending_count": 0,
        "blocked_pending_count": 2,
    }

    assert review_queue_tools.summarize_triage(
        queue_summary=queue_summary,
        actionability_summary=actionability_summary,
    ) == {
        "recommendation": "blocked_pending_backlog",
        "rationale": ["blocked_pending_backlog"],
    }


def test_summarize_workflow_budget_reports_targets_and_over_budget_reasons():
    queue_summary = {
        "pending_age_status": "warn",
        "review_latency_status": "escalate",
        "thresholds_seconds": {
            "pending_age_warn": 86400,
            "review_latency_warn": 43200,
        },
    }
    actionability_summary = {
        "actionable_pending_count": 2,
        "judgment_pending_count": 1,
        "blocked_pending_count": 3,
    }

    assert review_queue_tools.summarize_workflow_budget(
        queue_summary=queue_summary,
        actionability_summary=actionability_summary,
    ) == {
        "target_pending_age_seconds": 86400,
        "target_review_latency_seconds": 43200,
        "within_budget": False,
        "over_budget_reasons": ["pending_age_warn", "review_latency_escalate"],
        "pending_actionable_count": 2,
        "pending_judgment_count": 1,
        "pending_blocked_count": 3,
    }


def test_prioritize_retire_suggestions_preserves_concrete_row_type_and_order():
    bad = QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id="bad",
        status="pending",
        created_at=T0,
        constraint_kind="known_issue",
        constraint_text="bad candidate",
        constraint_target={},
        source_verifier_outcome={"status": "bad", "reason": "regressed"},
    )
    good = QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id="good",
        status="pending",
        created_at=T0,
        constraint_kind="known_issue",
        constraint_text="proven stable",
        constraint_target={},
        source_verifier_outcome={"status": "good", "reason": "stable"},
    )

    ordered = review_queue_tools.prioritize_retire_suggestions([bad, good])

    assert [row.constraint_text for row in ordered] == ["proven stable", "bad candidate"]
