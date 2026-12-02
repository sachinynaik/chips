from __future__ import annotations

from datetime import datetime, timezone
import hashlib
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
            "refs": {},
        },
        {
            "evidence_id": "struct:builder#retrieve",
            "kind": "structural",
            "label": "BriefBuilder._retrieve",
            "text": "BriefBuilder._retrieve selects inferred paths.",
            "refs": {},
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


def test_projection_prefers_task_anchor_and_source_backed_memory_over_helpers():
    brief = _brief()
    brief.task = "Fix recompute when no memory is cited"
    brief.evidence_bundle.evidence[:] = [
        EvidenceItem(
            evidence_id="struct:learning:_verification_outcome", kind="structural",
            label="unrelated helper", text="def _verification_outcome(): pass",
            weight=0.9,
        ),
        EvidenceItem(
            evidence_id="mem:source", kind="memory", label="cited-memory extractor",
            text="def cited_memory_ids(): pass", weight=0.3,
            refs={"evidence_refs": [{
                "revision": "a" * 40, "path": "src/chips/compiler/learning.py",
                "start_line": 1, "end_line": 1,
                "quote": "def cited_memory_ids(): pass",
            }]},
        ),
        EvidenceItem(
            evidence_id="struct:learning:recompute", kind="structural",
            label="recompute", text="def recompute(): pass", weight=0.1,
        ),
    ]

    projection = context_brief_to_agent_projection(brief)

    assert [item["evidence_id"] for item in projection["evidence"]] == [
        "struct:learning:recompute", "mem:source",
    ]
    memory = projection["evidence"][1]
    assert memory["refs"]["evidence_refs"] == [{
        "kind": "git_span",
        "revision": "a" * 40,
        "path": "src/chips/compiler/learning.py",
        "start_line": 1,
        "end_line": 1,
        "quote_sha256": hashlib.sha256(memory["text"].encode()).hexdigest(),
    }]
    assert "quote" not in memory["refs"]["evidence_refs"][0]
    assert brief.evidence_bundle.evidence[1].refs["evidence_refs"][0]["quote"] == memory["text"]


def test_projection_uses_exact_short_branch_span_for_large_structural_body():
    brief = _brief()
    brief.task = "Fix recompute when no memory is cited"
    lines = ["def recompute():"] + ["    setup = 1"] * 110 + [
        "    cited_memory_ids = load_ids()",
        "    if cited_memory_ids:",
        "        retrieved_memories = filter_cited(retrieved_memories)",
    ] + ["    finish = 1"] * 20
    quote = "\n".join(lines)
    brief.evidence_bundle.evidence[:] = [EvidenceItem(
        evidence_id="struct:learning:recompute", kind="structural", label="recompute",
        text=quote, weight=0.1,
        refs={"evidence_refs": [{
            "revision": "a" * 40, "path": "src/chips/compiler/learning.py",
            "start_line": 10, "end_line": 10 + len(lines) - 1, "quote": quote,
        }]},
    )]

    projected = context_brief_to_agent_projection(brief)["evidence"][0]
    span = projected["refs"]["evidence_refs"][0]

    assert "if cited_memory_ids:" in projected["text"]
    assert len(projected["text"]) < len(quote) / 2
    assert projected["text"] == "\n".join(lines[span["start_line"] - 10:span["end_line"] - 9])
    assert span["quote_sha256"] == hashlib.sha256(projected["text"].encode()).hexdigest()


def test_projection_prefers_task_named_call_over_unrelated_condition():
    brief = _brief()
    brief.task = "Ensure accepted verification invokes recompute during cooldown"
    lines = ["def submit_verification_result():"] + ["    setup = 1"] * 100 + [
        "    if verification_result.outcome == 'accepted':",
        "        persist_result()",
        "    conn.commit()",
        "    BriefLearningService(conn).maybe_recompute(tenant_id=tenant_id)",
    ] + ["    finish = 1"] * 20
    quote = "\n".join(lines)
    brief.evidence_bundle.evidence[:] = [EvidenceItem(
        evidence_id="struct:feedback:submit_verification_result",
        kind="structural", label="submit_verification_result", text=quote,
        refs={"evidence_refs": [{
            "revision": "a" * 40, "path": "src/chips/mcp/modules/feedback.py",
            "start_line": 1, "end_line": len(lines), "quote": quote,
        }]},
    )]

    projected = context_brief_to_agent_projection(brief)["evidence"][0]

    assert "maybe_recompute(tenant_id=tenant_id)" in projected["text"]
    assert "conn.commit()" in projected["text"]


def test_projection_requires_lossless_bundle_when_soft_context_exists():
    brief = _brief()
    brief.evidence_bundle = None

    with pytest.raises(ValueError, match="lossless EvidenceBundle"):
        context_brief_to_agent_projection(brief)


def test_projection_rejects_a_bundle_belonging_to_another_brief():
    # F9: the identity check had no test; deleting it left the suite green.
    from dataclasses import replace

    brief = _brief()
    assert brief.evidence_bundle is not None
    brief.evidence_bundle = replace(brief.evidence_bundle, bundle_id=uuid4())

    with pytest.raises(ValueError, match="must match the brief identity"):
        context_brief_to_agent_projection(brief)


@pytest.mark.parametrize("evidence_limit", [0, -1])
def test_projection_rejects_non_positive_evidence_limit(evidence_limit: int):
    with pytest.raises(ValueError, match="evidence_limit"):
        context_brief_to_agent_projection(_brief(), evidence_limit=evidence_limit)
