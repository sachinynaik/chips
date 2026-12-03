from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from chips.compiler.models import QueuedConstraintRetireSuggestion
from chips.mcp.tools.constraints import (
    get_retire_suggestions,
    review_retire_suggestion,
    supersede_constraint,
)


def _suggestion(*, verifier_status: str | None, status: str = "pending") -> QueuedConstraintRetireSuggestion:
    return QueuedConstraintRetireSuggestion(
        id=uuid4(),
        tenant_id="tenant-x",
        constraint_id=uuid4(),
        source_brief_outcome_id=uuid4(),
        source_brief_id=uuid4(),
        accepted_hypothesis_id="strong",
        status=status,
        created_at=datetime(2026, 8, 9, tzinfo=timezone.utc),
        reviewed_at=None,
        constraint_kind="known_issue",
        constraint_text="retire stale warning",
        constraint_target={"path": "src/pay.py"},
        source_verifier_outcome=(
            {"status": verifier_status, "reason": "test"}
            if verifier_status is not None
            else None
        ),
    )


def test_supersede_constraint_calls_tenant_scoped_repository(monkeypatch):
    superseded_id = uuid4()
    replacement_id = uuid4()
    supersession_id = uuid4()

    class FakeRepository:
        def __init__(self, conn):
            self.conn = conn

        def supersede(self, **kwargs):
            assert kwargs == {
                "superseded_constraint_id": superseded_id,
                "replacement_constraint_id": replacement_id,
                "tenant_id": "tenant-x",
                "source_ref": "operator:checkout-review",
            }
            return supersession_id

    monkeypatch.setattr("chips.mcp.tools.constraints.ConstraintRepository", FakeRepository)

    result = supersede_constraint(
        object(),
        superseded_constraint_id=str(superseded_id),
        replacement_constraint_id=str(replacement_id),
        source_ref="operator:checkout-review",
        tenant_id="tenant-x",
    )

    assert result == {
        "status": "ok",
        "supersession_id": str(supersession_id),
        "superseded_constraint_id": str(superseded_id),
        "replacement_constraint_id": str(replacement_id),
        "tenant_id": "tenant-x",
    }


def test_review_retire_suggestion_is_advisory_when_verifier_is_not_ready(monkeypatch):
    """Owner ruling 2026-11-30: the shadow verifier label is advice, never a block."""
    suggestion = _suggestion(verifier_status="unknown")
    review_calls: list[tuple[str, str | None]] = []

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, suggestion_id, tenant_id=None):
            assert suggestion_id == suggestion.id
            assert tenant_id == "tenant-x"
            return suggestion

        def review(self, suggestion_id, *, resolution, tenant_id=None):
            review_calls.append((resolution, tenant_id))
            return True

    monkeypatch.setattr(
        "chips.mcp.tools.constraints.ConstraintRetireSuggestionRepository",
        FakeRepo,
    )

    result = review_retire_suggestion(
        object(),
        suggestion_id=str(suggestion.id),
        resolution="retired",
        tenant_id="tenant-x",
    )

    assert result == {
        "status": "ok",
        "suggestion_id": str(suggestion.id),
        "reviewed": True,
        "resolution": "retired",
        "retire_readiness": "hold",
    }
    assert review_calls == [("retired", "tenant-x")]


def test_review_retire_suggestion_allows_retire_when_verifier_is_ready(monkeypatch):
    suggestion = _suggestion(verifier_status="good")
    review_calls: list[tuple[str, str | None]] = []

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, suggestion_id, tenant_id=None):
            return suggestion

        def review(self, suggestion_id, *, resolution, tenant_id=None):
            review_calls.append((resolution, tenant_id))
            return True

    monkeypatch.setattr(
        "chips.mcp.tools.constraints.ConstraintRetireSuggestionRepository",
        FakeRepo,
    )

    result = review_retire_suggestion(
        object(),
        suggestion_id=str(suggestion.id),
        resolution="retired",
        tenant_id="tenant-x",
    )

    assert result == {
        "status": "ok",
        "suggestion_id": str(suggestion.id),
        "reviewed": True,
        "resolution": "retired",
        "retire_readiness": "ready",
    }
    assert review_calls == [("retired", "tenant-x")]


def test_review_retire_suggestion_allows_dismissed_even_when_not_ready(monkeypatch):
    suggestion = _suggestion(verifier_status="bad")
    review_calls: list[tuple[str, str | None]] = []

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, suggestion_id, tenant_id=None):
            return suggestion

        def review(self, suggestion_id, *, resolution, tenant_id=None):
            review_calls.append((resolution, tenant_id))
            return True

    monkeypatch.setattr(
        "chips.mcp.tools.constraints.ConstraintRetireSuggestionRepository",
        FakeRepo,
    )

    result = review_retire_suggestion(
        object(),
        suggestion_id=str(suggestion.id),
        resolution="dismissed",
        tenant_id="tenant-x",
    )

    assert result == {
        "status": "ok",
        "suggestion_id": str(suggestion.id),
        "reviewed": True,
        "resolution": "dismissed",
        "retire_readiness": "do_not_retire",
    }
    assert review_calls == [("dismissed", "tenant-x")]


def test_review_retire_suggestion_returns_not_found_without_review(monkeypatch):
    review_calls: list[str] = []
    suggestion_id = str(uuid4())

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def get(self, suggestion_id, tenant_id=None):
            return None

        def review(self, suggestion_id, *, resolution, tenant_id=None):
            review_calls.append(resolution)
            return True

    monkeypatch.setattr(
        "chips.mcp.tools.constraints.ConstraintRetireSuggestionRepository",
        FakeRepo,
    )

    result = review_retire_suggestion(
        object(),
        suggestion_id=suggestion_id,
        resolution="retired",
        tenant_id="tenant-x",
    )

    assert result == {
        "status": "not_found",
        "suggestion_id": suggestion_id,
        "reviewed": False,
        "resolution": "retired",
        "retire_readiness": None,
    }
    assert review_calls == []


def test_get_retire_suggestions_surfaces_workflow_budget_summary(monkeypatch):
    suggestion = _suggestion(verifier_status="good")

    class FakeRepo:
        def __init__(self, conn):
            self.conn = conn

        def list(self, **kwargs):
            return [suggestion]

    monkeypatch.setattr(
        "chips.mcp.tools.constraints.ConstraintRetireSuggestionRepository",
        FakeRepo,
    )
    monkeypatch.setattr(
        "chips.mcp.tools.constraints._utcnow",
        lambda: datetime(2026, 8, 9, 12, tzinfo=timezone.utc),
    )

    result = get_retire_suggestions(object(), tenant_id="tenant-x")

    assert result["workflow_budget_summary"]["target_pending_age_seconds"] == 86400
    assert result["workflow_budget_summary"]["target_review_latency_seconds"] == 86400
    assert result["workflow_budget_summary"]["within_budget"] is True
