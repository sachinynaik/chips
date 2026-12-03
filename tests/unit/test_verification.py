from __future__ import annotations

import pytest

from chips.compiler.verification import VerificationCheck, VerificationResult
from chips.compiler.verification import validate_source_artifacts


def test_all_passing_checks_produce_an_accepted_result() -> None:
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123", "find:def456"),
            ),
            VerificationCheck(
                check_id="rule:payment-before-inventory",
                kind="rule",
                status="passed",
                source_artifact_ids=("rule:payment-before-inventory",),
            ),
        ]
    )

    assert result.outcome == "accepted"
    assert result.checks[0].check_id == "rule:payment-before-inventory"


def test_any_failing_check_produces_a_rejected_result() -> None:
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="failed",
                source_artifact_ids=("diff:abc123",),
            ),
            VerificationCheck(
                check_id="rule:payment-before-inventory",
                kind="rule",
                status="passed",
                source_artifact_ids=("rule:payment-before-inventory",),
            ),
        ]
    )

    assert result.outcome == "rejected"


def test_failure_signature_includes_failed_check_kind() -> None:
    test_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="shared-check-id",
                kind="test",
                status="failed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    rule_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="shared-check-id",
                kind="rule",
                status="failed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )

    assert test_result.failure_signature != rule_result.failure_signature


def test_equivalent_check_sets_have_order_independent_verification_payloads() -> None:
    passed = VerificationCheck(
        check_id="rule:payment-before-inventory",
        kind="rule",
        status="passed",
        source_artifact_ids=("rule:payment-before-inventory",),
    )
    failed = VerificationCheck(
        check_id="test:checkout-race",
        kind="test",
        status="failed",
        source_artifact_ids=("diff:abc123",),
    )

    first = VerificationResult.from_checks([passed, failed])
    second = VerificationResult.from_checks([failed, passed])

    assert first.to_payload() == second.to_payload()
    assert first.failure_signature == second.failure_signature


def test_check_canonicalizes_lossless_artifact_ids_before_serialization() -> None:
    first = VerificationCheck(
        check_id="test:checkout-race",
        kind="test",
        status="failed",
        source_artifact_ids=("mem:checkout", "diff:checkout"),
    )
    second = VerificationCheck(
        check_id="test:checkout-race",
        kind="test",
        status="failed",
        source_artifact_ids=("diff:checkout", "mem:checkout"),
    )

    assert first == second
    assert VerificationResult.from_checks([first]).to_payload() == (
        VerificationResult.from_checks([second]).to_payload()
    )


def test_mixed_available_and_unavailable_checks_are_inconclusive() -> None:
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            ),
            VerificationCheck(
                check_id="trace:checkout-1",
                kind="trace",
                status="unavailable",
                source_artifact_ids=("span:trace-1/span-1",),
            ),
        ]
    )

    assert result.outcome == "inconclusive"


def test_absent_checks_are_explicitly_verification_unavailable() -> None:
    assert VerificationResult.from_checks([]).outcome == "verification_unavailable"


def test_check_requires_nonempty_lossless_source_artifact_ids() -> None:
    with pytest.raises(ValueError, match="source_artifact_ids"):
        VerificationCheck(
            check_id="test:checkout-race",
            kind="test",
            status="passed",
            source_artifact_ids=(),
        )


@pytest.mark.parametrize("source_artifact_ids", ["diff:abc123", ["diff:abc123"]])
def test_check_requires_an_immutable_artifact_id_sequence(source_artifact_ids) -> None:
    with pytest.raises(ValueError, match="source_artifact_ids must be a tuple"):
        VerificationCheck(
            check_id="test:checkout-race",
            kind="test",
            status="passed",
            source_artifact_ids=source_artifact_ids,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [("kind", "llm_judge"), ("status", "probably_passed")],
)
def test_check_rejects_unknown_runtime_literals(field: str, value: str) -> None:
    values = {
        "check_id": "test:checkout-race",
        "kind": "test",
        "status": "passed",
        "source_artifact_ids": ("diff:abc123",),
    }
    values[field] = value

    with pytest.raises(ValueError, match=field):
        VerificationCheck(**values)  # type: ignore[arg-type]


def test_check_rejects_duplicate_source_artifact_ids() -> None:
    with pytest.raises(ValueError, match="unique"):
        VerificationCheck(
            check_id="test:checkout-race",
            kind="test",
            status="passed",
            source_artifact_ids=("diff:abc123", "diff:abc123"),
        )


def test_check_rejects_non_string_runtime_identifiers() -> None:
    with pytest.raises(ValueError, match="check_id"):
        VerificationCheck(  # type: ignore[arg-type]
            check_id=7,
            kind="test",
            status="passed",
            source_artifact_ids=("diff:abc123",),
        )


def test_duplicate_check_ids_are_rejected() -> None:
    check = VerificationCheck(
        check_id="test:checkout-race",
        kind="test",
        status="passed",
        source_artifact_ids=("diff:abc123",),
    )

    with pytest.raises(ValueError, match="unique"):
        VerificationResult.from_checks([check, check])


def test_direct_result_construction_cannot_claim_an_accepted_outcome_without_checks() -> None:
    with pytest.raises(ValueError, match="outcome"):
        VerificationResult("accepted", ())


def test_direct_result_construction_rejects_noncanonical_check_order() -> None:
    test_check = VerificationCheck(
        check_id="test:checkout-race",
        kind="test",
        status="passed",
        source_artifact_ids=("diff:abc123",),
    )
    rule_check = VerificationCheck(
        check_id="rule:payment-before-inventory",
        kind="rule",
        status="passed",
        source_artifact_ids=("rule:payment-before-inventory",),
    )

    with pytest.raises(ValueError, match="canonical check order"):
        VerificationResult("accepted", (test_check, rule_check))


def test_verification_result_payload_round_trips_with_a_schema_version() -> None:
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )

    payload = result.to_payload()

    assert payload["schema_version"] == 3
    assert payload["execution_metadata"] == {}
    assert payload["failure_signature"] is None
    assert VerificationResult.from_payload(payload) == result


def test_rejected_result_derives_a_stable_failure_signature_and_metadata() -> None:
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="failed",
                source_artifact_ids=("diff:abc123",),
            )
        ],
        execution_metadata={"adapter": "test", "exit_code": "1"},
    )

    payload = result.to_payload()

    assert payload["execution_metadata"] == {"adapter": "test", "exit_code": "1"}
    assert payload["failure_signature"]
    assert VerificationResult.from_payload(payload) == result


def test_v2_payload_remains_readable_after_failure_signature_expands() -> None:
    result = VerificationResult.from_payload(
        {
            "schema_version": 2,
            "outcome": "rejected",
            "execution_metadata": {},
            "failure_signature": "e53335614bafff79ef222f81ac8907d9dcf1faeb45ec1476b00aba52b3fd1556",
            "checks": [
                {
                    "check_id": "shared-check-id",
                    "kind": "test",
                    "status": "failed",
                    "source_artifact_ids": ["diff:abc123"],
                }
            ],
        }
    )

    assert result.outcome == "rejected"
    assert result.to_payload()["schema_version"] == 3
    assert result.to_payload()["failure_signature"] != (
        "e53335614bafff79ef222f81ac8907d9dcf1faeb45ec1476b00aba52b3fd1556"
    )


def test_v1_payload_remains_readable_with_empty_v2_fields() -> None:
    result = VerificationResult.from_payload(
        {
            "schema_version": 1,
            "outcome": "accepted",
            "checks": [
                {
                    "check_id": "test:checkout-race",
                    "kind": "test",
                    "status": "passed",
                    "source_artifact_ids": ["diff:abc123"],
                }
            ],
        }
    )

    assert result.execution_metadata == ()
    assert result.failure_signature is None


def test_verification_result_payload_rejects_unknown_schema_version() -> None:
    with pytest.raises(ValueError, match="schema_version"):
        VerificationResult.from_payload(
            {
                "schema_version": 99,
                "outcome": "verification_unavailable",
                "checks": [],
            }
        )


def test_verification_result_payload_rejects_forged_outcome() -> None:
    with pytest.raises(ValueError, match="outcome"):
        VerificationResult.from_payload(
            {
                "schema_version": 1,
                "outcome": "accepted",
                "checks": [
                    {
                        "check_id": "test:checkout-race",
                        "kind": "test",
                        "status": "failed",
                        "source_artifact_ids": ["diff:abc123"],
                    }
                ],
            }
        )


def test_source_artifact_validation_accepts_only_resolvable_artifacts() -> None:
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123", "find:def456"),
            )
        ]
    )

    validate_source_artifacts(result, lambda artifact_id: {"id": artifact_id})


def test_source_artifact_validation_fails_closed_for_a_dangling_reference() -> None:
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123", "find:missing"),
            )
        ]
    )

    with pytest.raises(ValueError, match="find:missing"):
        validate_source_artifacts(
            result,
            lambda artifact_id: None if artifact_id == "find:missing" else {"id": artifact_id},
        )
