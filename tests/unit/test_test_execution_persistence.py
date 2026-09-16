from __future__ import annotations

from unittest.mock import MagicMock

import pytest


def test_persist_test_execution_observation_uses_immutable_artifact_repository() -> None:
    from chips.verifier.test_execution import (
        TestExecutionObservation,
        persist_test_execution_observation,
    )

    repository = MagicMock()
    repository.capture.return_value = True
    observation = TestExecutionObservation(
        check_id="test:focused",
        exit_code=0,
        payload={
            "command": ["pytest", "-q"],
            "exit_code": 0,
            "stdout": "1 passed\n",
            "stderr": "",
            "timed_out": False,
        },
    )

    assert persist_test_execution_observation(
        repository, tenant_id="tenant-a", observation=observation
    ) is True
    repository.capture.assert_called_once_with(
        "tenant-a",
        observation.artifact_id,
        "test_execution",
        observation.payload,
    )


def test_test_execution_observation_derives_and_freezes_its_artifact_identity() -> None:
    from chips.verifier.test_execution import TestExecutionObservation

    source_payload = {
        "command": ["pytest", "-q"],
        "exit_code": 1,
        "stdout": "",
        "stderr": "1 failed",
        "timed_out": False,
    }
    observation = TestExecutionObservation(
        check_id="test:focused",
        exit_code=1,
        payload=source_payload,
    )
    original_artifact_id = observation.artifact_id

    source_payload["stderr"] = "mutated"

    assert observation.payload["stderr"] == "1 failed"
    assert observation.artifact_id == original_artifact_id
    with pytest.raises(TypeError, match="immutable"):
        observation.payload["stderr"] = "also-mutated"


def test_test_execution_observation_rejects_payload_status_mismatch() -> None:
    from chips.verifier.test_execution import TestExecutionObservation

    with pytest.raises(ValueError, match="exit_code"):
        TestExecutionObservation(
            check_id="test:focused",
            exit_code=1,
            payload={
                "command": ["pytest", "-q"],
                "exit_code": 0,
                "stdout": "",
                "stderr": "",
                "timed_out": False,
            },
        )
