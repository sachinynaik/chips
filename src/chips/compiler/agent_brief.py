"""Deterministic, bounded agent-facing projections of lossless context briefs.

``ContextBrief`` remains the persistence/audit artifact.  This module is the
only allowed route from that artifact to a coding-agent payload: it exposes
actionable, citable context without serializing the full snapshot or relying
on an LLM-written summary.
"""

from __future__ import annotations

from typing import Any

from chips.compiler.file_selection import FileSelection
from chips.compiler.models import ContextBrief, EvidenceItem, SourceStatus


AGENT_BRIEF_PROJECTION_SCHEMA_VERSION = 1
DEFAULT_AGENT_EVIDENCE_LIMIT = 8


def _file_selection_to_projection(selection: FileSelection) -> dict[str, Any]:
    return {
        "origin": selection.origin.value,
        "repository_id": str(selection.repository_id) if selection.repository_id else None,
        "candidate_limit": selection.candidate_limit,
        "items": [
            {
                "path": item.path,
                "source_commit_ids": list(item.source_commit_ids),
            }
            for item in selection.items
        ],
        "rejected_candidate_count": selection.rejected_candidate_count,
    }


def _source_status_to_projection(status: SourceStatus) -> dict[str, str]:
    """Expose availability and reason, not audit-only probe timestamps."""
    return {"status": status.status, "detail": status.detail}


def _evidence_to_projection(item: EvidenceItem) -> dict[str, str]:
    return {
        "evidence_id": item.evidence_id,
        "kind": item.kind,
        "label": item.label,
        "text": item.text,
    }


def context_brief_to_agent_projection(
    brief: ContextBrief,
    *,
    evidence_limit: int = DEFAULT_AGENT_EVIDENCE_LIMIT,
) -> dict[str, Any]:
    """Render the deterministic agent input from a lossless brief.

    Hard constraints are already rendered verbatim by the compiler. Soft
    evidence retains canonical IDs so an agent can cite it, but is bounded and
    never duplicated through the snapshot's retrieved/ranked/compressed views.
    The LLM-generated ``compressed_context`` is deliberately excluded.
    """
    if evidence_limit < 1:
        raise ValueError("evidence_limit must be at least one")
    if brief.evidence_bundle is None:
        raise ValueError("agent projection requires a lossless EvidenceBundle")
    if brief.evidence_bundle.bundle_id != brief.brief_id:
        raise ValueError("agent projection EvidenceBundle must match the brief identity")

    return {
        "schema_version": AGENT_BRIEF_PROJECTION_SCHEMA_VERSION,
        "task": brief.task,
        "task_kind": brief.task_kind,
        "scope": brief.scope,
        "constraints": list(brief.hard_constraints),
        "forbidden_edits": list(brief.forbidden_edits),
        "allowed_edits": list(brief.allowed_edits),
        "file_selection": _file_selection_to_projection(brief.file_selection),
        "files": list(brief.retrieved.files),
        "symbols": list(brief.retrieved.symbols),
        "related_tests": list(brief.retrieved.tests),
        "data_sources": {
            name: _source_status_to_projection(status)
            for name, status in sorted(brief.data_sources.items())
        },
        "evidence": [
            _evidence_to_projection(item)
            for item in brief.evidence_bundle.evidence[:evidence_limit]
        ],
    }
