from __future__ import annotations

from unittest.mock import MagicMock

import pytest


def test_rule_observation_preserves_external_result_and_persists_it() -> None:
    from chips.verifier.rule_observation import RuleEvaluationObservation, persist_rule_observation

    observation = RuleEvaluationObservation(
        check_id="rule:payment-before-inventory",
        rule_id="gorule-104",
        satisfied=True,
        payload={"decision": "allow", "input_hash": "abc"},
    )
    repository = MagicMock()
    repository.capture.return_value = True

    assert observation.check().status == "passed"
    assert persist_rule_observation(
        repository, tenant_id="tenant-a", observation=observation
    ) is True
    repository.capture.assert_called_once_with(
        "tenant-a", observation.artifact_id, "rule_evaluation", observation.payload
    )


def test_rule_observation_rejects_missing_rule_identity() -> None:
    from chips.verifier.rule_observation import RuleEvaluationObservation

    with pytest.raises(ValueError, match="rule_id"):
        RuleEvaluationObservation(
            check_id="rule:payment-before-inventory",
            rule_id="",
            satisfied=None,
            payload={},
        )


def test_rule_observation_detaches_from_mutable_source_payload() -> None:
    from chips.verifier.rule_observation import RuleEvaluationObservation

    source_payload = {"facts": {"payment_id": "pay-1"}}
    observation = RuleEvaluationObservation(
        check_id="rule:payment-before-inventory",
        rule_id="gorule-104",
        satisfied=True,
        payload=source_payload,
    )
    original_artifact_id = observation.artifact_id

    source_payload["facts"]["payment_id"] = "pay-2"

    assert observation.payload["rule_payload"] == {"facts": {"payment_id": "pay-1"}}
    assert observation.artifact_id == original_artifact_id
    with pytest.raises(TypeError, match="immutable"):
        observation.payload["rule_payload"]["facts"]["payment_id"] = "pay-3"
