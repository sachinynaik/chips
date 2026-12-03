"""Lossless, non-speculative diagnostics for one compiled brief."""

from __future__ import annotations

from dataclasses import dataclass

from chips.compiler.models import ContextBrief


@dataclass(frozen=True)
class BriefCompositionDiagnostic:
    """Observed composition boundaries retained by a ``ContextBrief`` snapshot.

    A source that did not justify a selected path is intentionally described as
    ``without_selected_path``. The snapshot does not retain enough information
    to assert whether raw-Git lookup, path admission, or the cap caused that
    outcome.
    """

    retrieved_memory_count: int
    memory_source_ids: tuple[str, ...]
    sources_without_selected_path: tuple[str, ...]
    file_selection_origin: str
    selected_file_count: int
    selected_source_commit_ids: tuple[str, ...]
    rejected_candidate_count: int
    structural_symbol_count: int
    related_test_count: int
    hard_constraint_count: int
    evidence_count_by_kind: dict[str, int]
    data_source_statuses: dict[str, str]
    governor_triggered: bool

    def to_payload(self) -> dict[str, object]:
        return {
            "retrieved_memory_count": self.retrieved_memory_count,
            "memory_source_ids": list(self.memory_source_ids),
            "sources_without_selected_path": list(self.sources_without_selected_path),
            "file_selection_origin": self.file_selection_origin,
            "selected_file_count": self.selected_file_count,
            "selected_source_commit_ids": list(self.selected_source_commit_ids),
            "rejected_candidate_count": self.rejected_candidate_count,
            "structural_symbol_count": self.structural_symbol_count,
            "related_test_count": self.related_test_count,
            "hard_constraint_count": self.hard_constraint_count,
            "evidence_count_by_kind": dict(self.evidence_count_by_kind),
            "data_source_statuses": dict(self.data_source_statuses),
            "governor_triggered": self.governor_triggered,
        }


def _unique_nonblank(values: list[object]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value.strip() or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return tuple(result)


def diagnose_brief_composition(brief: ContextBrief) -> BriefCompositionDiagnostic:
    """Summarize exactly the evidence-selection state persisted in ``brief``."""
    memory_sources = _unique_nonblank(
        [memory.get("source") for memory in brief.retrieved.memories if isinstance(memory, dict)]
    )
    selected_sources = _unique_nonblank(
        [source for item in brief.file_selection.items for source in item.source_commit_ids]
    )
    selected_source_set = set(selected_sources)
    evidence_count_by_kind: dict[str, int] = {}
    if brief.evidence_bundle is not None:
        for item in brief.evidence_bundle.evidence:
            evidence_count_by_kind[item.kind] = evidence_count_by_kind.get(item.kind, 0) + 1

    return BriefCompositionDiagnostic(
        retrieved_memory_count=len(brief.retrieved.memories),
        memory_source_ids=memory_sources,
        sources_without_selected_path=tuple(
            source for source in memory_sources if source not in selected_source_set
        ),
        file_selection_origin=brief.file_selection.origin.value,
        selected_file_count=len(brief.file_selection.items),
        selected_source_commit_ids=selected_sources,
        rejected_candidate_count=brief.file_selection.rejected_candidate_count,
        structural_symbol_count=len(brief.retrieved.symbols),
        related_test_count=len(brief.retrieved.tests),
        hard_constraint_count=len(brief.hard_constraints),
        evidence_count_by_kind=dict(sorted(evidence_count_by_kind.items())),
        data_source_statuses={
            name: status.status for name, status in sorted(brief.data_sources.items())
        },
        governor_triggered=brief.governor_decision.get("triggered") is True,
    )
