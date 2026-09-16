"""Pure adapters for observed deterministic verifier source states."""

from __future__ import annotations

from chips.compiler.verification import VerificationCheck
from chips.compiler.verification import VerificationCheckStatus


def check_test_execution(
    *,
    check_id: str,
    source_artifact_ids: tuple[str, ...],
    exit_code: int | None,
) -> VerificationCheck:
    """Translate an observed test exit code; absent execution stays unavailable."""

    if exit_code is not None and type(exit_code) is not int:
        raise ValueError("exit_code must be an integer or None")
    return VerificationCheck(
        check_id=check_id,
        kind="test",
        status="unavailable" if exit_code is None else "passed" if exit_code == 0 else "failed",
        source_artifact_ids=source_artifact_ids,
    )


def rule_check(
    *,
    check_id: str,
    source_artifact_ids: tuple[str, ...],
    satisfied: bool | None,
) -> VerificationCheck:
    """Translate a declared rule evaluation without inferring unavailable state."""

    return VerificationCheck(
        check_id=check_id,
        kind="rule",
        status=_boolean_status(satisfied),
        source_artifact_ids=source_artifact_ids,
    )


def finding_check(
    *,
    check_id: str,
    source_artifact_ids: tuple[str, ...],
    is_present: bool | None,
) -> VerificationCheck:
    """A present deterministic static finding is a failed verification check."""

    _require_optional_bool(is_present)
    return VerificationCheck(
        check_id=check_id,
        kind="finding",
        status=(
            "unavailable"
            if is_present is None
            else "failed"
            if is_present
            else "passed"
        ),
        source_artifact_ids=source_artifact_ids,
    )


def trace_check(
    *,
    check_id: str,
    source_artifact_ids: tuple[str, ...],
    matched: bool | None,
) -> VerificationCheck:
    """Translate a trace expectation match; missing traces remain unavailable."""

    return VerificationCheck(
        check_id=check_id,
        kind="trace",
        status=_boolean_status(matched),
        source_artifact_ids=source_artifact_ids,
    )


def _boolean_status(value: bool | None) -> VerificationCheckStatus:
    _require_optional_bool(value)
    if value is None:
        return "unavailable"
    return "passed" if value else "failed"


def _require_optional_bool(value: bool | None) -> None:
    if value is not None and type(value) is not bool:
        raise ValueError("observed state must be a bool or None")
