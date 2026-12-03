from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from chips.harvester.projection_rebuild_controller import (
    HarvesterProjectionRebuildController,
)


class _Ingestion:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    def rebuild_derived_from_truth(self) -> None:
        self.calls += 1
        if self.error is not None:
            raise self.error


class _StatusRepository:
    def __init__(self, *, complete: bool = True) -> None:
        self.run_id = uuid4()
        self.complete = complete
        self.events: list[tuple[str, UUID, str | None]] = []

    def mark_started(self) -> UUID:
        self.events.append(("started", self.run_id, None))
        return self.run_id

    def mark_succeeded(self, run_id: UUID) -> bool:
        self.events.append(("succeeded", run_id, None))
        return self.complete

    def mark_failed(self, error: str, run_id: UUID) -> bool:
        self.events.append(("failed", run_id, error))
        return True


def test_projection_rebuild_marks_a_completed_durable_run() -> None:
    ingestion = _Ingestion()
    status = _StatusRepository()

    result = HarvesterProjectionRebuildController(ingestion, status).rebuild()

    assert result == status.run_id
    assert ingestion.calls == 1
    assert status.events == [
        ("started", status.run_id, None),
        ("succeeded", status.run_id, None),
    ]


def test_projection_rebuild_marks_failure_after_atomic_rebuild_rollback() -> None:
    ingestion = _Ingestion(RuntimeError("pair failure"))
    status = _StatusRepository()

    with pytest.raises(RuntimeError, match="pair failure"):
        HarvesterProjectionRebuildController(ingestion, status).rebuild()

    assert status.events == [
        ("started", status.run_id, None),
        (
            "failed",
            status.run_id,
            "derived projection rebuild failed: RuntimeError: pair failure",
        ),
    ]


def test_projection_rebuild_fails_closed_when_status_completion_loses_ownership() -> None:
    status = _StatusRepository(complete=False)

    with pytest.raises(RuntimeError, match="projection rebuild status ownership was lost"):
        HarvesterProjectionRebuildController(_Ingestion(), status).rebuild()

    assert status.events == [
        ("started", status.run_id, None),
        ("succeeded", status.run_id, None),
    ]
