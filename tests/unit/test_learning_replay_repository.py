from __future__ import annotations

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from chips.compiler.learning_replay_repository import LearningReplayRepository
from chips.compiler.verification import VerificationCheck, VerificationResult


def _accepted_result() -> VerificationResult:
    return VerificationResult(
        outcome="accepted",
        checks=(
            VerificationCheck(
                check_id="test:unit",
                kind="test",
                status="passed",
                source_artifact_ids=("find:source",),
            ),
        )
    )


def test_capture_snapshots_exact_decision_policy_and_learning_policy():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    decision_id = uuid4()
    conn.execute.return_value.fetchall.return_value = [(decision_id, "pv:stable")]
    repository = LearningReplayRepository(conn)

    event = repository.capture(
        outcome_id=uuid4(),
        brief_id=uuid4(),
        tenant_id="tenant-a",
        verification_result=_accepted_result(),
        retrieved_memories=[{"id": "memory-a"}],
        ranked_signals=[{"item_id": "memory-a", "score": 0.8}],
        hypothesis_payload={"cited_evidence": ["mem:memory-a"]},
        commit=False,
    )

    assert event.status == "ready"
    assert event.decision_id == decision_id
    assert event.decision_policy_version == "pv:stable"
    assert event.learning_policy["version"] == "memory-feedback-v1"
    assert event.reward_inputs == _accepted_result().to_payload()
    insert_params = conn.execute.call_args_list[-1][0][1]
    assert insert_params[4] == decision_id
    assert insert_params[6] == "pv:stable"


@pytest.mark.parametrize(
    ("decision_rows", "reason"),
    [([], "missing_decision_log"), ([(uuid4(), "pv:a"), (uuid4(), "pv:b")], "ambiguous_decision_log")],
)
def test_capture_marks_missing_or_ambiguous_decision_as_unavailable(
    decision_rows: list[tuple], reason: str
):
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    conn.execute.return_value.fetchall.return_value = decision_rows

    event = LearningReplayRepository(conn).capture(
        outcome_id=uuid4(),
        brief_id=uuid4(),
        tenant_id="tenant-a",
        verification_result=_accepted_result(),
        retrieved_memories=[],
        ranked_signals=[],
        hypothesis_payload=None,
        commit=False,
    )

    assert event.status == "unavailable"
    assert event.reason == reason
    assert event.decision_id is None
    assert event.decision_policy_version is None


def test_capture_rejects_nonaccepted_verification_result():
    conn = MagicMock()
    rejected = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:unit",
                kind="test",
                status="failed",
                source_artifact_ids=("find:source",),
            )
        ]
    )

    with pytest.raises(ValueError, match="accepted"):
        LearningReplayRepository(conn).capture(
            outcome_id=uuid4(),
            brief_id=uuid4(),
            tenant_id="tenant-a",
            verification_result=rejected,
            retrieved_memories=[],
            ranked_signals=[],
            hypothesis_payload=None,
        )

    conn.execute.assert_not_called()


def test_capture_reuses_existing_event_without_replacing_its_inputs():
    outcome_id = uuid4()
    event_id = uuid4()
    decision_id = uuid4()
    brief_id = uuid4()
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = (
        event_id,
        outcome_id,
        brief_id,
        "tenant-a",
        "ready",
        None,
        decision_id,
        "pv:stable",
        {"version": "memory-feedback-v1", "outcome_weights": {"accepted": 0.05}},
        _accepted_result().to_payload(),
    )

    event = LearningReplayRepository(conn).capture(
        outcome_id=outcome_id,
        brief_id=brief_id,
        tenant_id="tenant-a",
        verification_result=_accepted_result(),
        retrieved_memories=[{"id": "changed"}],
        ranked_signals=[],
        hypothesis_payload=None,
        commit=False,
    )

    assert event.event_id == event_id
    assert event.decision_id == decision_id
    assert conn.execute.call_count == 1


def test_backfill_reconstructs_missing_event_from_lossless_outcome_inputs():
    conn = MagicMock()
    outcome_id = uuid4()
    brief_id = uuid4()
    verification = _accepted_result()
    scan_mock = MagicMock()
    scan_mock.fetchall.return_value = [
        (
            outcome_id,
            brief_id,
            "tenant-a",
            verification.to_payload(),
            [{"id": "memory-a"}],
            [{"item_type": "memory", "item_id": "memory-a", "score": 0.8}],
            {"cited_evidence": ["mem:memory-a"]},
        )
    ]
    conn.execute.return_value = scan_mock
    repository = LearningReplayRepository(conn)

    with patch.object(repository, "capture") as capture:
        captured = repository.backfill(tenant_id="tenant-a")

    assert captured == 1
    capture.assert_called_once_with(
        outcome_id=outcome_id,
        brief_id=brief_id,
        tenant_id="tenant-a",
        verification_result=verification,
        retrieved_memories=[{"id": "memory-a"}],
        ranked_signals=[{"item_type": "memory", "item_id": "memory-a", "score": 0.8}],
        hypothesis_payload={"cited_evidence": ["mem:memory-a"]},
        commit=False,
    )
    conn.commit.assert_called_once()


def test_capture_marks_malformed_learning_projection_unavailable():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    conn.execute.return_value.fetchall.return_value = [(uuid4(), "pv:stable")]

    event = LearningReplayRepository(conn).capture(
        outcome_id=uuid4(),
        brief_id=uuid4(),
        tenant_id="tenant-a",
        verification_result=_accepted_result(),
        retrieved_memories=None,
        ranked_signals=[],
        hypothesis_payload=None,
        commit=False,
    )

    assert event.status == "unavailable"
    assert event.reason == "malformed_learning_projection"
    assert event.decision_id is None
