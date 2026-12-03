from __future__ import annotations

import pytest

from chips.verifier.adapters import finding_check
from chips.verifier.adapters import rule_check
from chips.verifier.adapters import check_test_execution
from chips.verifier.adapters import trace_check


@pytest.mark.parametrize(
    ("exit_code", "expected_status"),
    [(0, "passed"), (1, "failed"), (None, "unavailable")],
)
def test_test_execution_check_maps_observed_exit_codes_without_inference(
    exit_code: int | None, expected_status: str
) -> None:
    check = check_test_execution(
        check_id="test:checkout-race",
        source_artifact_ids=("diff:abc123",),
        exit_code=exit_code,
    )

    assert check.kind == "test"
    assert check.status == expected_status


@pytest.mark.parametrize("exit_code", [False, True, 0.0, "0"])
def test_test_execution_check_rejects_non_integer_runtime_values(exit_code) -> None:
    with pytest.raises(ValueError, match="exit_code must be an integer or None"):
        check_test_execution(
            check_id="test:checkout-race",
            source_artifact_ids=("diff:abc123",),
            exit_code=exit_code,
        )


@pytest.mark.parametrize(
    ("satisfied", "expected_status"),
    [(True, "passed"), (False, "failed"), (None, "unavailable")],
)
def test_rule_check_preserves_observed_rule_state(
    satisfied: bool | None, expected_status: str
) -> None:
    check = rule_check(
        check_id="rule:payment-before-inventory",
        source_artifact_ids=("rule:104",),
        satisfied=satisfied,
    )

    assert check.kind == "rule"
    assert check.status == expected_status


@pytest.mark.parametrize(
    ("is_present", "expected_status"),
    [(False, "passed"), (True, "failed"), (None, "unavailable")],
)
def test_finding_check_treats_present_static_finding_as_a_failure(
    is_present: bool | None, expected_status: str
) -> None:
    check = finding_check(
        check_id="finding:unsafe-sql",
        source_artifact_ids=("find:abc123def456",),
        is_present=is_present,
    )

    assert check.kind == "finding"
    assert check.status == expected_status


@pytest.mark.parametrize(
    ("matched", "expected_status"),
    [(True, "passed"), (False, "failed"), (None, "unavailable")],
)
def test_trace_check_preserves_observed_expectation_match(
    matched: bool | None, expected_status: str
) -> None:
    check = trace_check(
        check_id="trace:checkout-rollback",
        source_artifact_ids=("span:trace-1/span-2",),
        matched=matched,
    )

    assert check.kind == "trace"
    assert check.status == expected_status


@pytest.mark.parametrize(
    ("adapter", "keyword"),
    [
        (rule_check, "satisfied"),
        (finding_check, "is_present"),
        (trace_check, "matched"),
    ],
)
@pytest.mark.parametrize("value", [0, 1, "false"])
def test_boolean_adapters_reject_non_boolean_runtime_values(adapter, keyword, value) -> None:
    with pytest.raises(ValueError, match="must be a bool or None"):
        adapter(
            check_id="check:runtime-type",
            source_artifact_ids=("diff:abc123",),
            **{keyword: value},
        )
