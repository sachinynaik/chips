"""Lifecycle-safe orchestration for rebuilding derived harvester projections."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID


class ProjectionRebuilder(Protocol):
    """Rebuilds only derived data from immutable raw commit truth."""

    def rebuild_derived_from_truth(self) -> None: ...


class ProjectionRebuildStatusRepository(Protocol):
    """Fenced lifecycle operations used by one projection rebuild."""

    def mark_started(self) -> UUID: ...

    def mark_succeeded(self, run_id: UUID) -> bool: ...

    def mark_failed(self, error: str, run_id: UUID) -> bool: ...


class HarvesterProjectionRebuildController:
    """Expose rebuild success or atomic failure through durable health state."""

    def __init__(
        self,
        rebuilder: ProjectionRebuilder,
        status_repository: ProjectionRebuildStatusRepository,
    ) -> None:
        self._rebuilder = rebuilder
        self._status_repository = status_repository

    def rebuild(self) -> UUID:
        run_id = self._status_repository.mark_started()
        try:
            self._rebuilder.rebuild_derived_from_truth()
        except Exception as error:
            failure = f"derived projection rebuild failed: {type(error).__name__}: {error}"
            if not self._status_repository.mark_failed(failure, run_id):
                raise RuntimeError("projection rebuild failure status ownership was lost") from error
            raise
        if not self._status_repository.mark_succeeded(run_id):
            raise RuntimeError("projection rebuild status ownership was lost")
        return run_id
