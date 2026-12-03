"""Fail-closed treatment-brief relevance checks for forward pilots."""

from __future__ import annotations

import re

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
    words = re.sub(r"([A-Z])([A-Z][a-z])", r"\1 \2", value)
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", words)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", words.casefold()).split())


def _lossless_relevance_corpus(persisted_brief: PersistedBrief) -> str:
    """Return only citable evidence and source-linked file-selection metadata.

    Selection paths are immutable brief provenance: an inferred path is backed
    by the raw Git commit IDs recorded on its ``SelectedFile``. They can prove
    task coverage without treating compressed prose as evidence.
    """
    brief = persisted_brief.brief
    bundle = brief.evidence_bundle
    if bundle is None:
        return ""
    evidence = (
        f"{item.label}\n{item.text}"
        for item in (*bundle.constraints, *bundle.evidence)
    )
    selected_paths = (
        item.path
        for item in brief.file_selection.items
        if item.source_commit_ids
    )
    return "\n".join(_normalized(value) for value in (*evidence, *selected_paths))


def assert_brief_relevance(task: ForwardTask, persisted_brief: PersistedBrief) -> None:
    """Require every declared anchor in lossless evidence or selected paths."""
    if not task.brief_relevance_anchors:
        return
    bundle = persisted_brief.brief.evidence_bundle
    if bundle is None:
        raise BriefRelevanceError("treatment brief has no lossless EvidenceBundle")
    corpus = _lossless_relevance_corpus(persisted_brief)
    missing = [anchor for anchor in task.brief_relevance_anchors if _normalized(anchor) not in corpus]
    if missing:
        raise BriefRelevanceError(
            "treatment brief lacks lossless evidence for anchors: " + ", ".join(missing),
            diagnostic=diagnose_brief_composition(persisted_brief.brief),
        )
