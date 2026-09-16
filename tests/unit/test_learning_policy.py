from __future__ import annotations

import pytest

from chips.compiler.learning_policy import LearningPolicy


def test_learning_policy_snapshot_is_versioned_and_accepted_only():
    policy = LearningPolicy(
        version="memory-feedback-v1",
        outcome_weights={"accepted": 0.05},
    )

    assert policy.reward_for("accepted") == 0.05
    assert policy.reward_for("rejected") is None
    assert policy.reward_for("ignored") is None
    assert policy.snapshot() == {
        "version": "memory-feedback-v1",
        "outcome_weights": {"accepted": 0.05},
    }


@pytest.mark.parametrize(
    ("version", "weights"),
    [
        ("", {"accepted": 0.05}),
        ("memory-feedback-v1", {}),
        ("memory-feedback-v1", {"rejected": -0.10}),
        ("memory-feedback-v1", {"accepted": 0.0}),
    ],
)
def test_learning_policy_rejects_non_replayable_contracts(
    version: str, weights: dict[str, float]
):
    with pytest.raises(ValueError):
        LearningPolicy(version=version, outcome_weights=weights)
