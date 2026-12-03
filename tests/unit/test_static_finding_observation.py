from __future__ import annotations

from unittest.mock import MagicMock

import pytest


def test_static_finding_observation_is_lossless_and_persistable() -> None:
    from chips.verifier.static_finding_observation import (
        StaticFindingObservation,
        persist_static_finding_observation,
    )

    observation = StaticFindingObservation(
        check_id="finding:bandit:B105",
        is_present=True,
        payload={"path": "src/auth.py", "rule_id": "B105", "line": 21},
    )
    repository = MagicMock()
    repository.capture.return_value = True

    assert observation.artifact_id.startswith("find:")
    assert observation.check().status == "failed"
    assert persist_static_finding_observation(
        repository, tenant_id="tenant-a", observation=observation
    ) is True
    repository.capture.assert_called_once_with(
        "tenant-a", observation.artifact_id, "static_finding", observation.payload
    )


def test_static_finding_observation_preserves_absent_and_unavailable_states() -> None:
    from chips.verifier.static_finding_observation import StaticFindingObservation

    absent = StaticFindingObservation(
        check_id="finding:bandit:B105",
        is_present=False,
        payload={"path": "src/auth.py", "rule_id": "B105"},
    )
    unavailable = StaticFindingObservation(
        check_id="finding:bandit:B105",
        is_present=None,
        payload={"analyzer": "bandit", "reason": "not_configured"},
    )

    assert absent.check().status == "passed"
    assert unavailable.check().status == "unavailable"


def test_static_finding_observation_freezes_mutable_input_and_hashes_status() -> None:
    from chips.verifier.static_finding_observation import StaticFindingObservation

    source_payload = {"path": "src/auth.py", "rule_id": "B105"}
    present = StaticFindingObservation(
        check_id="finding:bandit:B105",
        is_present=True,
        payload=source_payload,
    )
    absent = StaticFindingObservation(
        check_id="finding:bandit:B105",
        is_present=False,
        payload=source_payload,
    )

    source_payload["path"] = "src/mutated.py"

    assert present.payload["finding_payload"]["path"] == "src/auth.py"
    assert present.artifact_id != absent.artifact_id
    with pytest.raises(TypeError, match="immutable"):
        present.payload["finding_payload"]["path"] = "src/mutated.py"
