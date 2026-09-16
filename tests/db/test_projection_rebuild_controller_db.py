from __future__ import annotations

import pytest

from chips.harvester.health import describe_harvester_health
from chips.harvester.projection_rebuild_controller import (
    HarvesterProjectionRebuildController,
)
from chips.harvester.status_repository import HarvesterStatusRepository
from chips.ops.rebuild_harvester_projections import rebuild_harvester_projections


class _FailingRebuilder:
    def rebuild_derived_from_truth(self) -> None:
        raise RuntimeError("injected projection failure")


def test_projection_rebuild_operation_persists_successful_lifecycle(conn, psycopg_url: str) -> None:
    run_id = rebuild_harvester_projections(psycopg_url)

    status = HarvesterStatusRepository(conn).get()

    assert status is not None
    assert status.last_run_result == "succeeded"
    assert status.active_run_id is None
    assert status.last_error is None
    assert status.last_succeeded_at is not None
    assert run_id is not None


def test_projection_rebuild_failure_is_durable_and_actionable_in_health(conn) -> None:
    with pytest.raises(RuntimeError, match="injected projection failure"):
        HarvesterProjectionRebuildController(
            _FailingRebuilder(), HarvesterStatusRepository(conn)
        ).rebuild()

    status = HarvesterStatusRepository(conn).get()
    assert status is not None
    health = describe_harvester_health(None, run_status=status)

    assert status.last_run_result == "failed"
    assert status.last_error == (
        "derived projection rebuild failed: RuntimeError: injected projection failure"
    )
    assert health["operator_action"] == "rebuild_derived_projections"
    assert health["recoverability_status"] == "recoverable"
