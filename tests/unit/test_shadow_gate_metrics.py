from __future__ import annotations

from uuid import uuid4

import pytest

from chips.verifier.shadow_gate_metrics import ShadowGateAdjudication, measure_shadow_gate


def _adjudication(
    *,
    verifier_outcome: str,
    reference_outcome: str,
    decision_id=None,
) -> ShadowGateAdjudication:
    return ShadowGateAdjudication(
        decision_id=decision_id or uuid4(),
        verifier_outcome=verifier_outcome,
        reference_outcome=reference_outcome,
    )


def test_measure_shadow_gate_computes_confusion_counts_and_error_rates() -> None:
    metrics = measure_shadow_gate(
        [
            _adjudication(verifier_outcome="bad", reference_outcome="bad"),
            _adjudication(verifier_outcome="bad", reference_outcome="good"),
            _adjudication(verifier_outcome="good", reference_outcome="good"),
            _adjudication(verifier_outcome="good", reference_outcome="bad"),
        ]
    )

    assert metrics.reviewed_decisions == 4
    assert metrics.true_positives == 1
    assert metrics.false_positives == 1
    assert metrics.true_negatives == 1
    assert metrics.false_negatives == 1
    assert metrics.false_positive_rate == 0.5
    assert metrics.false_negative_rate == 0.5


def test_measure_shadow_gate_excludes_unknown_and_contested_decisions() -> None:
    contested_id = uuid4()
    metrics = measure_shadow_gate(
        [
            _adjudication(verifier_outcome="unknown", reference_outcome="good"),
            _adjudication(
                decision_id=contested_id,
                verifier_outcome="bad",
                reference_outcome="bad",
            ),
            _adjudication(
                decision_id=contested_id,
                verifier_outcome="bad",
                reference_outcome="good",
            ),
            _adjudication(verifier_outcome="good", reference_outcome="good"),
        ]
    )

    assert metrics.reviewed_decisions == 1
    assert metrics.excluded_unknown == 1
    assert metrics.excluded_contested == 1
    assert metrics.true_negatives == 1
    assert metrics.false_positive_rate == 0.0
    assert metrics.false_negative_rate is None


def test_adjudication_rejects_noncanonical_labels() -> None:
    with pytest.raises(ValueError, match="unsupported verifier outcome"):
        ShadowGateAdjudication(
            decision_id=uuid4(),
            verifier_outcome="maybe",  # type: ignore[arg-type]
            reference_outcome="good",
        )
