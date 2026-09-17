from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from chips.compiler.agent_brief import (
    AGENT_BRIEF_PROJECTION_SCHEMA_VERSION,
    context_brief_to_agent_projection,
)
from chips.compiler.file_selection import FileSelection, FileSelectionOrigin, SelectedFile
from chips.compiler.models import (
    ContextBrief,
    EvidenceBundle,
    EvidenceItem,
    RetrievedItems,
    SourceStatus,
)


def _brief() -> ContextBrief:
    brief_id = uuid4()
    return ContextBrief(
        brief_id=brief_id,
        task="Make file selection auditable",
        scope="compiler",
        generated_at=datetime(2026, 9, 17, tzinfo=timezone.utc),
        latency_ms=12,
        task_kind="feature",
        retrieved=RetrievedItems(
            files=["src/chips/compiler/builder.py"],
            symbols=["struct:src/chips/compiler/builder.py#BriefBuilder._retrieve"],
            tests=["tests/compiler/test_builder.py"],
        ),
        ranked_signals=[],
        hard_constraints=["MUST NOT: use compressed text as evidence"],
        compressed_context="This LLM summary must never be sent to the agent projection.",
        forbidden_edits=["src/chips/compiler/brief_snapshot.py"],
        allowed_edits=["src/chips/compiler/builder.py"],
        data_sources={
            "file_signals": SourceStatus(status="available"),
            "related_tests": SourceStatus(status="unavailable", detail="no association"),
        },
        file_selection=FileSelection(
            origin=FileSelectionOrigin.INFERRED,
            repository_id=uuid4(),
            candidate_limit=30,
            items=(
                SelectedFile(
                    path="src/chips/compiler/builder.py",
                    source_commit_ids=("deadbeef",),
                ),
            ),
        ),
        evidence_bundle=EvidenceBundle(
            bundle_id=brief_id,
            constraints=[
                EvidenceItem(
                    evidence_id="con:1",
                    kind="constraint",
                    label="constraint",
                    text="MUST NOT: use compressed text as evidence",
                    weight=1.0,
                    constraint_kind="invariant",
                )
            ],
            evidence=[
                EvidenceItem(
                    evidence_id="mem:1",
                    kind="memory",
                    label="selection provenance",
                    text="Raw Git sources justify inferred paths.",
                    weight=0.9,
                ),
                EvidenceItem(
                    evidence_id="struct:builder#retrieve",
                    kind="structural",
                    label="BriefBuilder._retrieve",
                    text="BriefBuilder._retrieve selects inferred paths.",
                    weight=0.8,
                ),
            ],
        ),
    )


def test_projection_is_deterministic_citable_and_excludes_audit_only_text():
    projection = context_brief_to_agent_projection(_brief())

    assert projection["schema_version"] == AGENT_BRIEF_PROJECTION_SCHEMA_VERSION
    assert projection["task"] == "Make file selection auditable"
    assert projection["constraints"] == ["MUST NOT: use compressed text as evidence"]
    assert projection["evidence"] == [
        {
            "evidence_id": "mem:1",
            "kind": "memory",
            "label": "selection provenance",
            "text": "Raw Git sources justify inferred paths.",
        },
        {
            "evidence_id": "struct:builder#retrieve",
            "kind": "structural",
            "label": "BriefBuilder._retrieve",
            "text": "BriefBuilder._retrieve selects inferred paths.",
        },
    ]
    assert projection["file_selection"]["origin"] == "inferred"
    assert projection["files"] == ["src/chips/compiler/builder.py"]
    assert projection["symbols"] == ["struct:src/chips/compiler/builder.py#BriefBuilder._retrieve"]
    assert projection["related_tests"] == ["tests/compiler/test_builder.py"]
    assert projection["data_sources"]["related_tests"] == {
        "status": "unavailable",
        "detail": "no association",
    }
    assert "compressed_context" not in projection
    assert "This LLM summary" not in str(projection)
    assert "ranked_signals" not in projection
    assert "retrieved" not in projection


def test_projection_caps_soft_evidence_without_dropping_hard_constraints():
    brief = _brief()

    projection = context_brief_to_agent_projection(brief, evidence_limit=1)

    assert projection["constraints"] == brief.hard_constraints
    assert [item["evidence_id"] for item in projection["evidence"]] == ["mem:1"]


def test_projection_requires_lossless_bundle_when_soft_context_exists():
    brief = _brief()
    brief.evidence_bundle = None

    with pytest.raises(ValueError, match="lossless EvidenceBundle"):
        context_brief_to_agent_projection(brief)


@pytest.mark.parametrize("evidence_limit", [0, -1])
def test_projection_rejects_non_positive_evidence_limit(evidence_limit: int):
    with pytest.raises(ValueError, match="evidence_limit"):
        context_brief_to_agent_projection(_brief(), evidence_limit=evidence_limit)
