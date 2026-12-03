from __future__ import annotations

from unittest.mock import MagicMock, call

import pytest


def test_assemble_verification_result_uses_observed_adapter_checks() -> None:
    from chips.verifier.execution import assemble_verification_result
    from chips.verifier.rule_observation import RuleEvaluationObservation
    from chips.verifier.trace_observation import TraceExpectationObservation

    trace_observation = TraceExpectationObservation(
        check_id="trace:checkout-rollback",
        trace_id="0123456789abcdef0123456789abcdef",
        matched=False,
        payload={"rollback": "concurrent-access"},
    )
    rule_observation = RuleEvaluationObservation(
        check_id="rule:payment-before-inventory",
        rule_id="gorule-104",
        satisfied=True,
        payload={"decision": "allow"},
    )
    result = assemble_verification_result(
        [trace_observation, rule_observation],
        execution_metadata={"runner": "external-adapter"},
    )

    assert result.outcome == "rejected"
    assert [check.check_id for check in result.checks] == [
        "rule:payment-before-inventory",
        "trace:checkout-rollback",
    ]
    assert result.checks[1].source_artifact_ids == (trace_observation.artifact_id,)
    assert result.execution_metadata == (("runner", "external-adapter"),)


def test_assemble_verification_result_without_sources_fails_closed() -> None:
    from chips.verifier.execution import assemble_verification_result

    result = assemble_verification_result([])

    assert result.outcome == "verification_unavailable"
    assert result.checks == ()


def test_capture_and_assemble_persists_lossless_observations_before_result() -> None:
    from chips.verifier.execution import capture_and_assemble_verification_result
    from chips.verifier.rule_observation import RuleEvaluationObservation
    from chips.verifier.trace_observation import TraceExpectationObservation

    rule_observation = RuleEvaluationObservation(
        check_id="rule:payment-before-inventory",
        rule_id="gorule-104",
        satisfied=True,
        payload={"decision": "allow"},
    )
    trace_observation = TraceExpectationObservation(
        check_id="trace:checkout-rollback",
        trace_id="0123456789abcdef0123456789abcdef",
        matched=False,
        payload={"rollback": "concurrent-access"},
    )
    artifact_writer = MagicMock()

    result = capture_and_assemble_verification_result(
        artifact_writer,
        tenant_id="tenant-a",
        observations=[rule_observation, trace_observation],
        execution_metadata={"runner": "trusted-local"},
    )

    assert result.outcome == "rejected"
    artifact_writer.capture.assert_has_calls(
        [
            call(
                "tenant-a",
                rule_observation.artifact_id,
                "rule_evaluation",
                rule_observation.payload,
            ),
            call(
                "tenant-a",
                trace_observation.artifact_id,
                "trace_expectation",
                trace_observation.payload,
            ),
        ]
    )


def test_capture_and_assemble_validates_before_persisting_invalid_observations() -> None:
    from chips.verifier.execution import capture_and_assemble_verification_result
    from chips.verifier.rule_observation import RuleEvaluationObservation

    first = RuleEvaluationObservation(
        check_id="rule:duplicate",
        rule_id="gorule-104",
        satisfied=True,
        payload={"decision": "allow"},
    )
    second = RuleEvaluationObservation(
        check_id="rule:duplicate",
        rule_id="gorule-105",
        satisfied=True,
        payload={"decision": "allow"},
    )
    artifact_writer = MagicMock()

    with pytest.raises(ValueError, match="verification check IDs must be unique"):
        capture_and_assemble_verification_result(
            artifact_writer,
            tenant_id="tenant-a",
            observations=[first, second],
        )

    artifact_writer.capture.assert_not_called()


def test_capture_and_assemble_rejects_result_citations_not_captured_from_observations() -> None:
    from chips.compiler.verification import VerificationCheck
    from chips.verifier.execution import capture_and_assemble_verification_result

    class MismatchedArtifactObservation:
        artifact_id = "artifact:captured"
        source_kind = "test_execution"
        payload = {"exit_code": 0}

        @staticmethod
        def check() -> VerificationCheck:
            return VerificationCheck(
                check_id="test:focused",
                kind="test",
                status="passed",
                source_artifact_ids=("artifact:not-captured",),
            )

    artifact_writer = MagicMock()

    with pytest.raises(ValueError, match="verification result cites uncaptured artifacts"):
        capture_and_assemble_verification_result(
            artifact_writer,
            tenant_id="tenant-a",
            observations=[MismatchedArtifactObservation()],
        )

    artifact_writer.capture.assert_not_called()
