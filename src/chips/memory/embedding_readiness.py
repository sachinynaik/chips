"""Fail-closed activation checks for a memory embedding space."""

from __future__ import annotations

from dataclasses import dataclass


class EmbeddingSpaceNotReadyError(RuntimeError):
    """Raised when activating a provider would hide active memory records."""


@dataclass(frozen=True)
class EmbeddingCorpusState:
    """Active corpus counts for one requested embedding-space identity."""

    active_records: int
    matching_records: int

    def __post_init__(self) -> None:
        if self.active_records < 0 or self.matching_records < 0:
            raise ValueError("embedding corpus counts cannot be negative")
        if self.matching_records > self.active_records:
            raise ValueError("matching records cannot exceed active records")

    @property
    def pending_records(self) -> int:
        return self.active_records - self.matching_records


def require_complete_embedding_space(state: EmbeddingCorpusState) -> None:
    """Reject provider activation until every active memory shares its space."""
    if state.pending_records:
        raise EmbeddingSpaceNotReadyError(
            f"{state.pending_records} active memory records require re-embedding "
            "before this embedding provider can be activated"
        )
