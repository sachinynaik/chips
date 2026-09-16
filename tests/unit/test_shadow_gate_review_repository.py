from __future__ import annotations

from uuid import uuid4

import pytest

from chips.verifier.shadow_gate_review_repository import (
    ShadowGateReview,
    ShadowGateReviewRepository,
)


class _Result:
    def __init__(self, row: tuple | None) -> None:
        self._row = row

    def fetchone(self):
        return self._row


class _Connection:
    def __init__(self) -> None:
        self.calls: list[tuple[object, tuple[object, ...]]] = []
        self.commits = 0

    def execute(self, query, params=()):
        self.calls.append((query, tuple(params)))
        if "COUNT(" in str(query):
            return _Result((1,))
        return _Result((uuid4(),))

    def commit(self) -> None:
        self.commits += 1


class _ReadConnection(_Connection):
    def execute(self, query, params=()):
        self.calls.append((query, tuple(params)))
        return _RowsResult(
            [
                (uuid4(), "bad", "good"),
                (uuid4(), "unknown", "bad"),
            ]
        )


class _RowsResult:
    def __init__(self, rows: list[tuple]) -> None:
        self._rows = rows

    def fetchall(self):
        return self._rows


def test_record_inserts_append_only_review_only_for_labeled_tenant_decision() -> None:
    connection = _Connection()
    review = ShadowGateReview(
        decision_id=uuid4(),
        reviewer="operator-a",
        reference_outcome="bad",
        evidence_artifact_ids=("review:incident-42",),
        note="Confirmed regression in production trace.",
    )

    review_id = ShadowGateReviewRepository(connection).record(review, tenant_id="tenant-a")

    query, params = connection.calls[1]
    assert "FROM cortex_decision_log" in str(query)
    assert "verifier_outcome IS NOT NULL" in str(query)
    assert params == (
        str(review.decision_id),
        "tenant-a",
        "operator-a",
        "bad",
        '["review:incident-42"]',
        "Confirmed regression in production trace.",
        str(review.decision_id),
        "tenant-a",
    )
    assert review_id is not None
    assert connection.commits == 1


def test_record_rejects_missing_lossless_review_evidence() -> None:
    class _MissingEvidenceConnection(_Connection):
        def execute(self, query, params=()):
            self.calls.append((query, tuple(params)))
            return _Result((0,))

    with pytest.raises(ValueError, match="unresolved or unrelated"):
        ShadowGateReviewRepository(_MissingEvidenceConnection()).record(
            ShadowGateReview(
                decision_id=uuid4(),
                reviewer="operator-a",
                reference_outcome="good",
                evidence_artifact_ids=("review:missing",),
            ),
            tenant_id="tenant-a",
        )


def test_adjudications_loads_verifier_and_human_labels_in_stable_order() -> None:
    connection = _ReadConnection()

    adjudications = ShadowGateReviewRepository(connection).adjudications(tenant_id="tenant-a")

    assert [(item.verifier_outcome, item.reference_outcome) for item in adjudications] == [
        ("bad", "good"),
        ("unknown", "bad"),
    ]
    query, params = connection.calls[0]
    assert "JOIN cortex_decision_log" in str(query)
    assert "ORDER BY review.created_at ASC, review.id ASC" in str(query)
    assert params == ("tenant-a", "tenant-a")
