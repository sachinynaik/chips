from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from uuid import uuid4


def _make_module(lossless_artifact_resolver=None):
    from chips.mcp.modules.feedback import FeedbackModule

    return FeedbackModule(
        conn_factory=MagicMock(),
        lossless_artifact_resolver=lossless_artifact_resolver,
    )


def test_feedback_module_name():
    assert _make_module().name == "feedback"


def test_submit_brief_feedback_returns_ack_payload():
    from chips.memory.outcome_repository import RecordedOutcome

    recorded_at = datetime.now(timezone.utc)
    outcome = RecordedOutcome(
        outcome_id=uuid4(),
        brief_id=uuid4(),
        tenant_id="tenant-x",
        outcome="accepted",
        note="helpful",
        created_at=recorded_at,
        deduplicated=False,
    )

    with (
        patch("chips.mcp.modules.feedback.BriefOutcomeRepository") as repo_cls,
        patch("chips.mcp.modules.feedback.BriefLearningService") as learning_cls,
    ):
        repo_cls.return_value.record_with_ack.return_value = outcome
        result = _make_module().submit_brief_feedback(
            brief_id=str(outcome.brief_id),
            outcome="accepted",
            tenant_id="tenant-x",
        )

    assert result["outcome_id"] == str(outcome.outcome_id)
    assert result["brief_id"] == str(outcome.brief_id)
    assert result["tenant_id"] == "tenant-x"
    assert result["outcome"] == "accepted"
    assert result["accepted_hypothesis_id"] is None
    assert result["resolved_constraint_ids"] == []
    assert result["retire_suggestion_ids"] == []
    learning_cls.return_value.maybe_recompute.assert_not_called()


def test_feedback_module_registers_tool():
    from mcp.server.fastmcp import FastMCP

    app = FastMCP("test")
    _make_module().register(app)
    assert "submit_brief_feedback" in app._tool_manager._tools
    assert "submit_verification_result" in app._tool_manager._tools
    assert "submit_brief_review" in app._tool_manager._tools
    assert "backfill_learning_replay" in app._tool_manager._tools
    assert "get_verification_lifecycle" in app._tool_manager._tools


def test_get_verification_lifecycle_returns_ordered_durable_events():
    from chips.verifier.lifecycle_repository import (
        VerificationLifecycleEvent,
        VerificationLifecycleReplay,
    )

    module = _make_module()
    conn = MagicMock()
    module._conn_factory.return_value = conn
    brief_id = uuid4()
    verification_id = uuid4()
    replay = VerificationLifecycleReplay(
        verification_id=verification_id,
        brief_id=brief_id,
        tenant_id="tenant-a",
        events=(
            VerificationLifecycleEvent(uuid4(), verification_id, brief_id, "tenant-a", 0, "submitted"),
            VerificationLifecycleEvent(uuid4(), verification_id, brief_id, "tenant-a", 1, "verifying"),
        ),
        verification_result=None,
        outcome_id=None,
    )

    with patch("chips.mcp.modules.feedback.VerificationLifecycleRepository") as lifecycle_repo:
        lifecycle_repo.return_value.get_for_brief.return_value = (replay,)
        result = module.get_verification_lifecycle(str(brief_id), tenant_id="tenant-a")

    lifecycle_repo.return_value.get_for_brief.assert_called_once_with(
        brief_id=brief_id,
        tenant_id="tenant-a",
    )
    conn.close.assert_called_once_with()
    assert result == {
        "brief_id": str(brief_id),
        "tenant_id": "tenant-a",
        "lifecycles": [
            {
                "verification_id": str(verification_id),
                "outcome_id": None,
                "verification_result": None,
                "events": [
                    {"event_index": 0, "state": "submitted"},
                    {"event_index": 1, "state": "verifying"},
                ],
            }
        ],
    }


def test_get_verification_lifecycle_rejects_malformed_brief_id_before_connection():
    module = _make_module()

    with pytest.raises(ValueError):
        module.get_verification_lifecycle("not-a-uuid", tenant_id="tenant-a")

    module._conn_factory.assert_not_called()


def test_backfill_learning_replay_rebuilds_then_recomputes_for_tenant():
    module = _make_module()
    conn = MagicMock()
    module._conn_factory.return_value = conn

    with (
        patch("chips.mcp.modules.feedback.LearningReplayRepository") as replay_repo,
        patch("chips.mcp.modules.feedback.BriefLearningService") as learning_service,
    ):
        replay_repo.return_value.backfill.return_value = 3
        result = module.backfill_learning_replay(tenant_id="tenant-a")

    replay_repo.return_value.backfill.assert_called_once_with(tenant_id="tenant-a")
    learning_service.return_value.maybe_recompute.assert_called_once_with(tenant_id="tenant-a")
    conn.close.assert_called_once_with()
    assert result == {"tenant_id": "tenant-a", "replayed_events": 3}


def test_backfill_learning_replay_closes_connection_and_does_not_learn_on_failure():
    module = _make_module()
    conn = MagicMock()
    module._conn_factory.return_value = conn

    with (
        patch("chips.mcp.modules.feedback.LearningReplayRepository") as replay_repo,
        patch("chips.mcp.modules.feedback.BriefLearningService") as learning_service,
        pytest.raises(ValueError, match="malformed"),
    ):
        replay_repo.return_value.backfill.side_effect = ValueError("malformed projection")
        module.backfill_learning_replay(tenant_id="tenant-a")

    learning_service.return_value.maybe_recompute.assert_not_called()
    conn.close.assert_called_once_with()


def test_backfill_learning_replay_fails_closed_without_tenant_in_strict_mode(monkeypatch):
    monkeypatch.setenv("CHIPS_REQUIRE_TENANT_ID", "1")

    with pytest.raises(ValueError, match="CHIPS_REQUIRE_TENANT_ID"):
        _make_module().backfill_learning_replay()


def test_submit_brief_review_persists_advisory_record_without_learning():
    from chips.compiler.brief_review_repository import RecordedBriefReview

    brief_id = uuid4()
    recorded_at = datetime.now(timezone.utc)
    review = RecordedBriefReview(
        review_id=uuid4(),
        brief_id=brief_id,
        tenant_id="tenant-x",
        reviewer="codex",
        verdict="needs_revision",
        created_at=recorded_at,
    )

    with (
        patch("chips.mcp.modules.feedback.BriefEvidenceBundleRepository") as bundle_repo,
        patch("chips.mcp.modules.feedback.BriefReviewRepository") as review_repo,
        patch("chips.mcp.modules.feedback.BriefLearningService") as learning_cls,
    ):
        bundle_repo.return_value.get_for_brief.return_value = None
        review_repo.return_value.record.return_value = review
        result = _make_module().submit_brief_review(
            brief_id=str(brief_id),
            reviewer="codex",
            verdict="needs_revision",
            relevance=3,
            completeness=2,
            clarity=4,
            constraint_safety=5,
            findings=["Missing the failing call path."],
            tenant_id="tenant-x",
        )

    assert result["review_id"] == str(review.review_id)
    assert result["quality_score"] == 3.5
    review_repo.return_value.record.assert_called_once()
    learning_cls.return_value.maybe_recompute.assert_not_called()


def test_submit_brief_review_rejects_unknown_evidence_citation():
    class _Bundle:
        @staticmethod
        def by_id(_: str) -> None:
            return None

    with patch("chips.mcp.modules.feedback.BriefEvidenceBundleRepository") as bundle_repo:
        bundle_repo.return_value.get_for_brief.return_value = _Bundle()
        with pytest.raises(ValueError, match="unknown evidence"):
            _make_module().submit_brief_review(
                brief_id=str(uuid4()),
                reviewer="codex",
                verdict="useful",
                relevance=5,
                completeness=5,
                clarity=5,
                constraint_safety=5,
                cited_evidence_ids=["find:not-present"],
                tenant_id="tenant-x",
            )


def test_submit_verification_result_derives_and_persists_the_outcome():
    from chips.compiler.verification import VerificationCheck, VerificationResult
    from chips.memory.outcome_repository import RecordedOutcome

    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    recorded = RecordedOutcome(
        outcome_id=uuid4(),
        brief_id=uuid4(),
        tenant_id="tenant-x",
        outcome="accepted",
        note="verified",
        created_at=datetime.now(timezone.utc),
    )

    with (
        patch("chips.mcp.modules.feedback.BriefOutcomeRepository") as repo_cls,
        patch("chips.mcp.modules.feedback.BriefLearningService") as learning_cls,
    ):
        repo_cls.return_value.record_with_ack.return_value = recorded
        result = _make_module(
            lossless_artifact_resolver=lambda artifact_id: {"id": artifact_id}
        ).submit_verification_result(
            brief_id=str(recorded.brief_id),
            verification_payload=verification.to_payload(),
            note="verified",
            tenant_id="tenant-x",
        )

    call = repo_cls.return_value.record_with_ack.call_args.kwargs
    assert call["outcome"] == "accepted"
    assert call["verification_result"] == verification
    assert call["source_artifact_resolver"]("diff:abc123") == {"id": "diff:abc123"}
    assert result["outcome"] == "accepted"
    learning_cls.return_value.maybe_recompute.assert_called_once_with(tenant_id="tenant-x")


def test_submit_verification_result_resolves_external_artifact_without_brief_bundle():
    from chips.compiler.verification import VerificationCheck, VerificationResult
    from chips.memory.outcome_repository import RecordedOutcome

    brief_id = uuid4()
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="trace:checkout",
                kind="trace",
                status="passed",
                source_artifact_ids=("trace:external",),
            )
        ]
    )
    recorded = RecordedOutcome(
        outcome_id=uuid4(),
        brief_id=brief_id,
        tenant_id="tenant-x",
        outcome="accepted",
        note=None,
        created_at=datetime.now(timezone.utc),
    )

    with (
        patch("chips.mcp.modules.feedback.BriefEvidenceBundleRepository") as bundle_repo,
        patch("chips.mcp.modules.feedback.VerificationArtifactRepository") as artifact_repo,
        patch("chips.mcp.modules.feedback.BriefOutcomeRepository") as outcome_repo,
        patch("chips.mcp.modules.feedback.BriefLearningService"),
    ):
        bundle_repo.return_value.get_for_brief.return_value = None
        artifact_repo.return_value.resolve.return_value = {"trace_id": "external"}
        outcome_repo.return_value.record_with_ack.return_value = recorded

        _make_module().submit_verification_result(
            brief_id=str(brief_id),
            verification_payload=verification.to_payload(),
            tenant_id="tenant-x",
        )

    artifact_repo.return_value.resolve.assert_called_with("tenant-x", "trace:external")
    resolver = outcome_repo.return_value.record_with_ack.call_args.kwargs[
        "source_artifact_resolver"
    ]
    assert resolver("trace:external") == {"trace_id": "external"}


def test_submit_verification_result_does_not_lookup_external_artifacts_without_tenant():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    class _Bundle:
        @staticmethod
        def by_id(artifact_id: str) -> object | None:
            if artifact_id == "mem:persisted":
                return {"memory_id": "persisted"}
            return None

    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:unscoped",
                kind="test",
                status="passed",
                source_artifact_ids=("mem:persisted", "trace:external"),
            )
        ]
    )

    with (
        patch("chips.mcp.modules.feedback.BriefEvidenceBundleRepository") as bundle_repo,
        patch("chips.mcp.modules.feedback.VerificationArtifactRepository") as artifact_repo,
        pytest.raises(ValueError, match="unresolved artifact"),
    ):
        bundle_repo.return_value.get_for_brief.return_value = _Bundle()
        artifact_repo.return_value.resolve.return_value = None
        _make_module().submit_verification_result(
            brief_id=str(uuid4()),
            verification_payload=verification.to_payload(),
        )

    artifact_repo.return_value.resolve.assert_not_called()


def test_submit_verification_result_fails_closed_for_an_unknown_artifact():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:unknown",
                kind="test",
                status="passed",
                source_artifact_ids=("test:not-stored",),
            )
        ]
    )

    with (
        patch("chips.mcp.modules.feedback.BriefEvidenceBundleRepository") as bundle_repo,
        patch("chips.mcp.modules.feedback.VerificationArtifactRepository") as artifact_repo,
    ):
        bundle_repo.return_value.get_for_brief.return_value = None
        artifact_repo.return_value.resolve.return_value = None
        with pytest.raises(ValueError, match="unresolved artifact"):
            _make_module().submit_verification_result(
                brief_id=str(uuid4()),
                verification_payload=verification.to_payload(),
                tenant_id="tenant-x",
            )


def test_feedback_module_forwards_edited_files():
    from chips.memory.outcome_repository import RecordedOutcome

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
        patch("chips.mcp.modules.feedback.BriefOutcomeRepository") as repo_cls,
        patch("chips.mcp.modules.feedback.BriefLearningService"),
    ):
        repo_cls.return_value.record_with_ack.return_value = outcome
        _make_module().submit_brief_feedback(
            brief_id=str(outcome.brief_id),
            outcome="accepted",
            tenant_id="tenant-x",
            edited_files=["src/auth.py"],
        )

    assert repo_cls.return_value.record_with_ack.call_args.kwargs["edited_files"] == [
        "src/auth.py"
    ]


def test_feedback_module_forwards_and_returns_outcome_authority_fields():
    from chips.memory.outcome_repository import RecordedOutcome

    recorded_at = datetime.now(timezone.utc)
    accepted_hypothesis_id = "strong"
    resolved_constraint_ids = (uuid4(), uuid4())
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
        patch("chips.mcp.modules.feedback.BriefOutcomeRepository") as repo_cls,
        patch("chips.mcp.modules.feedback.BriefLearningService"),
    ):
        repo_cls.return_value.record_with_ack.return_value = outcome
        result = _make_module().submit_brief_feedback(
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
