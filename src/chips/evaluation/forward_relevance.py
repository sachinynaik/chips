"""Fail-closed treatment-brief relevance checks for forward pilots."""

from __future__ import annotations

from chips.compiler.brief_composition_diagnostics import (
    BriefCompositionDiagnostic,
    diagnose_brief_composition,
)
from chips.evaluation.forward import ForwardTask, PersistedBrief


class BriefRelevanceError(ValueError):
    """Raised when a treatment brief lacks task-declared lossless evidence."""

    def __init__(
        self,
        message: str,
        *,
        diagnostic: BriefCompositionDiagnostic | None = None,
    ) -> None:
        super().__init__(message)
        self.diagnostic = diagnostic


def _normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def assert_brief_relevance(task: ForwardTask, persisted_brief: PersistedBrief) -> None:
    """Require every declared anchor in lossless evidence, never compressed text."""
    if not task.brief_relevance_anchors:
        return
    bundle = persisted_brief.brief.evidence_bundle
    if bundle is None:
        raise BriefRelevanceError("treatment brief has no lossless EvidenceBundle")
    corpus = "\n".join(
        _normalized(f"{item.label}\n{item.text}")
        for item in (*bundle.constraints, *bundle.evidence)
    )
    missing = [anchor for anchor in task.brief_relevance_anchors if _normalized(anchor) not in corpus]
    if missing:
        raise BriefRelevanceError(
            "treatment brief lacks lossless evidence for anchors: " + ", ".join(missing),
            diagnostic=diagnose_brief_composition(persisted_brief.brief),
        )
