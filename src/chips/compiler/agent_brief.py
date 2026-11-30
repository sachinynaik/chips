"""Deterministic, bounded agent-facing projections of lossless context briefs.

``ContextBrief`` remains the persistence/audit artifact.  This module is the
only allowed route from that artifact to a coding-agent payload: it exposes
actionable, citable context without serializing the full snapshot or relying
on an LLM-written summary.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from chips.compiler.file_selection import FileSelection
from chips.compiler.models import ContextBrief, EvidenceItem, SourceStatus
from chips.compiler.source_proof import source_lines
from chips.compiler.task_anchors import code_shaped_identifiers, task_words


AGENT_BRIEF_PROJECTION_SCHEMA_VERSION = 2
DEFAULT_AGENT_EVIDENCE_LIMIT = 2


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


def _terms(value: str) -> set[str]:
    words = re.findall(r"[a-z]+", value.casefold().replace("_", " "))
    return {
        "cite" if word.startswith("cit") else
        "memory" if word in {"memory", "memories"} else
        word[:-1] if len(word) > 4 and word.endswith("s") else word
        for word in words
    }


def _focused_git_span(item: EvidenceItem, task: str) -> tuple[str, dict[str, Any] | None]:
    """Use an exact branch excerpt only when task terms identify it confidently."""
    refs = item.refs.get("evidence_refs")
    if item.kind != "structural" or not isinstance(refs, list) or len(refs) != 1:
        return item.text, None
    span = refs[0]
    if (
        not isinstance(span, dict)
        or span.get("quote") != item.text
        or type(span.get("start_line")) is not int
        or len(item.text) <= 1200
    ):
        return item.text, None
    lines = source_lines(item.text)
    task_terms = _terms(task) - {"from", "with", "when", "that", "this", "only", "into"}
    candidates: list[tuple[int, int, int]] = []
    absence_branches: list[tuple[int, int, int]] = []
    absence_task = bool(task_terms.intersection({"no", "empty", "absent", "missing", "without"}))
    for index, line in enumerate(lines):
        if not line.lstrip().startswith("if "):
            continue
        direct = len(_terms(line).intersection(task_terms))
        start = max(0, index - 3)
        end = min(len(lines), index + 7)
        window = len(_terms("\n".join(lines[start:end])).intersection(task_terms))
        condition = line.strip()[3:].rstrip(":")
        truthiness_branch = bool(re.fullmatch(r"(?:not )?[A-Za-z_][A-Za-z0-9_]*", condition))
        if direct >= 2:
            candidates.append((direct, window, index))
            if absence_task and truthiness_branch:
                absence_branches.append((direct, window, index))
    if absence_task and absence_branches:
        _, _, index = max(absence_branches)
    else:
        call_terms = task_terms - {
            "source", "tenant", "brief", "test", "file", "result", "verified",
            "outcome", "accept", "accepted", "memory", "hypothesis", "payload",
            "evidence", "learning", "submit", "verification", "id",
        }
        calls: list[tuple[int, int]] = []
        for line_index, line in enumerate(lines):
            if line.lstrip().startswith(("def ", "async def ")):
                continue
            for name in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", line):
                overlap = len(_terms(name).intersection(call_terms))
                if overlap:
                    calls.append((overlap, line_index))
        if calls:
            _, index = max(calls)
        elif candidates:
            _, _, index = max(candidates)
        else:
            return item.text, None
    start = max(0, index - 4)
    end = min(len(lines), index + 6)
    excerpt = "\n".join(lines[start:end])
    return excerpt, {
        **span,
        "start_line": span["start_line"] + start,
        "end_line": span["start_line"] + end - 1,
        "quote": excerpt,
    }


def _evidence_to_projection(item: EvidenceItem, *, task: str = "") -> dict[str, Any]:
    # The database row UUID is an audit handle, not source identity. It changes
    # when the same source facts are ingested into a fresh store.
    text, focused_span = _focused_git_span(item, task)
    refs = {key: value for key, value in item.refs.items() if key != "memory_id"}
    source_refs = refs.get("evidence_refs")
    if isinstance(source_refs, list):
        if focused_span is not None:
            source_refs = [focused_span]
        refs["evidence_refs"] = [
            {
                **{key: value for key, value in ref.items() if key != "quote"},
                "kind": "git_span",
                "quote_sha256": hashlib.sha256(ref["quote"].encode("utf-8")).hexdigest(),
            }
            if isinstance(ref, dict) and isinstance(ref.get("quote"), str)
            else ref
            for ref in source_refs
        ]
    return {
        "evidence_id": item.evidence_id,
        "kind": item.kind,
        "label": item.label,
        "text": text,
        "refs": refs,
    }


def _selected_evidence(brief: ContextBrief, limit: int) -> list[EvidenceItem]:
    """Favor a task-named source symbol and one source-backed memory."""
    assert brief.evidence_bundle is not None
    items = brief.evidence_bundle.evidence
    structural = [item for item in items if item.kind == "structural"]

    def named_by(names: set[str]) -> list[EvidenceItem]:
        return sorted(
            (item for item in structural if item.evidence_id.rsplit(":", 1)[-1].casefold() in names),
            key=lambda item: (-item.weight, item.evidence_id),
        )

    # A2: code-shaped task terms win; plain words count only when no
    # code-shaped term names a symbol, so "run" cannot outrank resolve_brief.
    direct = named_by({name.casefold() for name in code_shaped_identifiers(brief.task)}) or named_by(
        {name.casefold() for name in task_words(brief.task)}
    )
    memories = sorted(
        (item for item in items if item.kind == "memory" and item.refs.get("evidence_refs")),
        key=lambda item: (-item.weight, item.evidence_id),
    )
    selected: list[EvidenceItem] = []
    for candidate in (direct[:1] + memories[:1] + direct[1:] + sorted(
        items, key=lambda item: (-item.weight, item.evidence_id)
    )):
        if candidate not in selected:
            selected.append(candidate)
        if len(selected) == limit:
            break
    return selected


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
        "constraint_evidence": [
            _evidence_to_projection(item)
            for item in brief.evidence_bundle.constraints
        ],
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
            _evidence_to_projection(item, task=brief.task)
            for item in _selected_evidence(brief, evidence_limit)
        ],
    }


def agent_brief_sha256(projection: dict[str, Any]) -> str:
    """Content identity, independent of run ID, wall time, and latency."""
    canonical = json.dumps(
        projection, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
