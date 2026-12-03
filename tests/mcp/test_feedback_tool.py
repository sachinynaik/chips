from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

from chips.memory.outcome_repository import RecordedOutcome


def test_submit_brief_feedback_exists():
    from chips.mcp import server

    assert hasattr(server, "submit_brief_feedback")


def test_submit_brief_feedback_returns_ack():
    recorded_at = datetime.now(timezone.utc)
    outcome = RecordedOutcome(
        outcome_id=uuid4(),
        brief_id=uuid4(),
        tenant_id="tenant-x",
        outcome="accepted",
        note=None,
        created_at=recorded_at,
        deduplicated=True,
    )

    with (
        patch("chips.mcp.server._get_conn", return_value=MagicMock()),
        patch("chips.mcp.server.BriefOutcomeRepository") as repo_cls,
        patch("chips.mcp.server.BriefLearningService") as learning_cls,
    ):
        repo_cls.return_value.record_with_ack.return_value = outcome
        from chips.mcp.server import submit_brief_feedback

        result = submit_brief_feedback(
            brief_id=str(outcome.brief_id),
            outcome="accepted",
            tenant_id="tenant-x",
            idempotency_key="retry-1",
        )

    assert result["outcome_id"] == str(outcome.outcome_id)
    assert result["deduplicated"] is True
    assert result["accepted_hypothesis_id"] is None
    assert result["resolved_constraint_ids"] == []
    assert result["retire_suggestion_ids"] == []
    learning_cls.return_value.maybe_recompute.assert_called_once_with(tenant_id="tenant-x")


def test_submit_brief_feedback_forwards_edited_files():
    recorded_at = datetime.now(timezone.utc)
    outcome = RecordedOutcome(
        outcome_id=uuid4(),
        brief_id=uuid4(),
        tenant_id="tenant-x",
        outcome="accepted",
        note=None,
        created_at=recorded_at,
        deduplicated=False,
    )

    with (
        patch("chips.mcp.server._get_conn", return_value=MagicMock()),
        patch("chips.mcp.server.BriefOutcomeRepository") as repo_cls,
        patch("chips.mcp.server.BriefLearningService"),
    ):
        repo_cls.return_value.record_with_ack.return_value = outcome
        from chips.mcp.server import submit_brief_feedback

        submit_brief_feedback(
            brief_id=str(outcome.brief_id),
            outcome="accepted",
            tenant_id="tenant-x",
            edited_files=["src/auth.py", "src/pay.py"],
        )

    assert repo_cls.return_value.record_with_ack.call_args.kwargs["edited_files"] == [
        "src/auth.py",
        "src/pay.py",
    ]


def test_submit_brief_feedback_forwards_and_returns_outcome_authority_fields():
    recorded_at = datetime.now(timezone.utc)
    accepted_hypothesis_id = "strong"
    resolved_constraint_ids = (uuid4(),)
    outcome = RecordedOutcome(
        outcome_id=uuid4(),
        brief_id=uuid4(),
        tenant_id="tenant-x",
        outcome="accepted",
        note=None,
        created_at=recorded_at,
        accepted_hypothesis_id=accepted_hypothesis_id,
        resolved_constraint_ids=resolved_constraint_ids,
        retire_suggestion_ids=(uuid4(),),
        deduplicated=False,
    )

    with (
        patch("chips.mcp.server._get_conn", return_value=MagicMock()),
        patch("chips.mcp.server.BriefOutcomeRepository") as repo_cls,
        patch("chips.mcp.server.BriefLearningService"),
    ):
        repo_cls.return_value.record_with_ack.return_value = outcome
        from chips.mcp.server import submit_brief_feedback

        result = submit_brief_feedback(
            brief_id=str(outcome.brief_id),
            outcome="accepted",
            tenant_id="tenant-x",
            accepted_hypothesis_id=accepted_hypothesis_id,
            resolved_constraint_ids=[str(value) for value in resolved_constraint_ids],
        )

    assert repo_cls.return_value.record_with_ack.call_args.kwargs[
        "accepted_hypothesis_id"
    ] == accepted_hypothesis_id
    assert repo_cls.return_value.record_with_ack.call_args.kwargs[
        "resolved_constraint_ids"
    ] == list(resolved_constraint_ids)
    assert result["accepted_hypothesis_id"] == accepted_hypothesis_id
    assert result["resolved_constraint_ids"] == [
        str(value) for value in resolved_constraint_ids
    ]
    assert result["retire_suggestion_ids"] == [
        str(value) for value in outcome.retire_suggestion_ids
    ]


def test_submit_brief_feedback_accepts_ranked_hypothesis_id_from_submit_hypotheses():
    from chips.mcp.server import submit_brief_feedback
    from chips.mcp.tools.hypotheses import submit_hypotheses

    brief_id = uuid4()
    ranked = submit_hypotheses(
        evidence_bundle={
            "bundle_id": str(brief_id),
            "constraints": [],
            "evidence": [
                {
                    "evidence_id": "mem:1",
                    "kind": "memory",
                    "label": "Memory 1",
                    "text": "retrieved memory",
                    "weight": 0.8,
                }
            ],
        },
        hypotheses=[
            {
                "hypothesis_id": "strong",
                "claim": "root cause",
                "mechanism": "bad state",
                "cited_evidence": ["mem:1"],
            }
        ],
    )
    accepted_hypothesis_id = ranked["ranked_hypotheses"][0]["hypothesis_id"]
    recorded_at = datetime.now(timezone.utc)
    outcome = RecordedOutcome(
        outcome_id=uuid4(),
        brief_id=brief_id,
        tenant_id="tenant-x",
        outcome="accepted",
        note=None,
        created_at=recorded_at,
        accepted_hypothesis_id=accepted_hypothesis_id,
        deduplicated=False,
    )

    with (
        patch("chips.mcp.server._get_conn", return_value=MagicMock()),
        patch("chips.mcp.server.BriefOutcomeRepository") as repo_cls,
        patch("chips.mcp.server.BriefLearningService"),
    ):
        repo_cls.return_value.record_with_ack.return_value = outcome
        result = submit_brief_feedback(
            brief_id=str(brief_id),
            outcome="accepted",
            tenant_id="tenant-x",
            accepted_hypothesis_id=accepted_hypothesis_id,
        )

    assert repo_cls.return_value.record_with_ack.call_args.kwargs[
        "accepted_hypothesis_id"
    ] == "strong"
    assert result["accepted_hypothesis_id"] == "strong"
