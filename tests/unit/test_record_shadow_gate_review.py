from __future__ import annotations

from unittest.mock import MagicMock, patch
from uuid import uuid4


def test_record_shadow_gate_review_builds_validated_review_and_closes_connection() -> None:
    decision_id = uuid4()
    review_id = uuid4()
    connection = MagicMock()
    with (
        patch("chips.ops.record_shadow_gate_review.psycopg.connect", return_value=connection),
        patch("chips.ops.record_shadow_gate_review.ShadowGateReviewRepository") as repository,
    ):
        repository.return_value.record.return_value = review_id
        from chips.ops.record_shadow_gate_review import record_shadow_gate_review

        result = record_shadow_gate_review(
            "postgresql://chips",
            tenant_id="tenant-a",
            decision_id=str(decision_id),
            reviewer="operator-a",
            reference_outcome="bad",
            evidence_artifact_ids=["review:incident-42"],
            note="Confirmed incident.",
        )

    assert result == review_id
    review = repository.return_value.record.call_args.args[0]
    assert review.decision_id == decision_id
    assert review.reference_outcome == "bad"
    assert review.evidence_artifact_ids == ("review:incident-42",)
    assert repository.return_value.record.call_args.kwargs == {"tenant_id": "tenant-a"}
    connection.close.assert_called_once_with()
