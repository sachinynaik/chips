from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from chips.compiler.brief_composition_diagnostics import diagnose_brief_composition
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
        task="Make a high-level task actionable",
        scope=None,
        generated_at=datetime.now(timezone.utc),
        latency_ms=0,
        task_kind="feature",
        retrieved=RetrievedItems(
            memories=[
                {"id": "mem-1", "source": "commit-a"},
                {"id": "mem-2", "source": "commit-b"},
                {"id": "mem-3", "source": "commit-a"},
                {"id": "mem-4"},
            ],
            symbols=["struct:one", "struct:two"],
            tests=["tests/test_one.py"],
        ),
        ranked_signals=[],
        hard_constraints=["MUST NOT: guess evidence"],
        compressed_context="legacy-only",
        data_sources={
            "file_signals": SourceStatus(status="unavailable", detail="no rows"),
            "related_tests": SourceStatus(status="available"),
        },
        governor_decision={"triggered": False},
        file_selection=FileSelection(
            origin=FileSelectionOrigin.INFERRED,
            repository_id=uuid4(),
            candidate_limit=30,
            rejected_candidate_count=2,
            items=(
                SelectedFile("src/chips/compiler/builder.py", ("commit-a",)),
            ),
        ),
        evidence_bundle=EvidenceBundle(
            bundle_id=brief_id,
            evidence=[
                EvidenceItem("mem:1", "memory", "memory", "relevant memory"),
                EvidenceItem("struct:1", "structural", "symbol", "relevant symbol"),
                EvidenceItem("struct:2", "structural", "symbol", "another symbol"),
            ],
        ),
    )


def test_diagnostic_reports_lossless_selection_and_evidence_boundaries():
    diagnostic = diagnose_brief_composition(_brief())

    assert diagnostic.to_payload() == {
        "retrieved_memory_count": 4,
        "memory_source_ids": ["commit-a", "commit-b"],
        "sources_without_selected_path": ["commit-b"],
        "file_selection_origin": "inferred",
        "selected_file_count": 1,
        "selected_source_commit_ids": ["commit-a"],
        "rejected_candidate_count": 2,
        "structural_symbol_count": 2,
        "related_test_count": 1,
        "hard_constraint_count": 1,
        "evidence_count_by_kind": {"memory": 1, "structural": 2},
        "data_source_statuses": {
            "file_signals": "unavailable",
            "related_tests": "available",
        },
        "governor_triggered": False,
    }


def test_diagnostic_never_claims_unselected_sources_failed_raw_git_resolution():
    diagnostic = diagnose_brief_composition(_brief())

    assert diagnostic.sources_without_selected_path == ("commit-b",)
    assert "unresolved" not in diagnostic.to_payload()
