from __future__ import annotations

from unittest.mock import MagicMock

import pytest


def test_trace_observation_is_lossless_and_persists_as_external_evidence() -> None:
    from chips.verifier.trace_observation import (
        TraceExpectationObservation,
        persist_trace_observation,
    )

    observation = TraceExpectationObservation(
        check_id="trace:checkout-rollback",
        trace_id="0123456789abcdef0123456789abcdef",
        matched=False,
        payload={"span_count": 3, "status": "rollback"},
    )
    repository = MagicMock()
    repository.capture.return_value = True

    assert observation.check().status == "failed"
    assert persist_trace_observation(
        repository, tenant_id="tenant-a", observation=observation
    ) is True
    repository.capture.assert_called_once_with(
        "tenant-a", observation.artifact_id, "trace_expectation", observation.payload
    )


def test_trace_observation_rejects_a_missing_trace_identity() -> None:
    from chips.verifier.trace_observation import TraceExpectationObservation

    with pytest.raises(ValueError, match="trace_id"):
        TraceExpectationObservation(
            check_id="trace:checkout-rollback",
            trace_id="",
            matched=None,
            payload={},
        )


def test_trace_observation_detaches_from_mutable_source_payload() -> None:
    from chips.verifier.trace_observation import TraceExpectationObservation

    source_payload = {"spans": [{"name": "inventory-check", "status": "ok"}]}
    observation = TraceExpectationObservation(
        check_id="trace:checkout-rollback",
        trace_id="0123456789abcdef0123456789abcdef",
        matched=False,
        payload=source_payload,
    )
    original_artifact_id = observation.artifact_id

    source_payload["spans"][0]["status"] = "error"

    assert observation.payload["trace_payload"] == {
        "spans": [{"name": "inventory-check", "status": "ok"}]
    }
    assert observation.artifact_id == original_artifact_id
    with pytest.raises(TypeError, match="immutable"):
        observation.payload["trace_payload"]["spans"][0]["status"] = "retrying"
