from datetime import datetime, timezone
from uuid import uuid4

import pytest

from chips.compiler.models import ContextBrief, EvidenceBundle, EvidenceItem, RetrievedItems
from chips.compiler.file_selection import FileSelection, FileSelectionOrigin, SelectedFile
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_relevance import BriefRelevanceError, assert_brief_relevance


def _task(*, anchors: tuple[str, ...]) -> ForwardTask:
    return ForwardTask(
        task_id="relevance", task_text="add coverage", base_revision="a" * 40,
        acceptance_contract_artifact_id="contract:relevance", task_kind="feature",
        source_refs=("contract:relevance",), brief_relevance_anchors=anchors,
    )


def _persisted(task: ForwardTask, evidence: list[EvidenceItem]) -> PersistedBrief:
    brief_id = uuid4()
    brief = ContextBrief(
        brief_id=brief_id, task=task.task_text, scope=None,
        generated_at=datetime.now(timezone.utc), latency_ms=0, task_kind="feature",
        retrieved=RetrievedItems(), ranked_signals=[], hard_constraints=[], compressed_context="ignored",
        evidence_bundle=EvidenceBundle(bundle_id=brief_id, evidence=evidence),
    )
    return PersistedBrief(task, brief, task.base_revision, f"brief:{brief_id}")


def test_relevance_accepts_each_anchor_in_lossless_evidence() -> None:
    task = _task(anchors=("ContextBrief", "snapshot"))
    persisted = _persisted(task, [
        EvidenceItem("struct:models", "structural", "ContextBrief model", "class ContextBrief"),
        EvidenceItem("struct:snapshot", "structural", "snapshot codec", "context brief snapshot"),
    ])
    assert_brief_relevance(task, persisted)


def test_relevance_matches_identifier_anchors_to_citable_symbol_and_history_labels() -> None:
    task = _task(anchors=("forward_pilot", "agent_trace"))
    persisted = _persisted(task, [
        EvidenceItem("struct:pilot", "structural", "ForwardPilotConfig", "forward pilot configuration"),
        EvidenceItem("mem:trace", "memory", "forward evaluation agent traces", "retain agent traces"),
    ])

    assert_brief_relevance(task, persisted)


def test_relevance_rejects_compressed_only_anchor() -> None:
    task = _task(anchors=("ContextBrief", "snapshot"))
    persisted = _persisted(task, [EvidenceItem("struct:models", "structural", "ContextBrief", "class ContextBrief")])
    persisted.brief.compressed_context = "ContextBrief snapshot MCP"
    with pytest.raises(BriefRelevanceError, match="snapshot") as error:
        assert_brief_relevance(task, persisted)

    assert error.value.diagnostic is not None
    assert error.value.diagnostic.retrieved_memory_count == 0
    assert error.value.diagnostic.file_selection_origin == "unavailable"


def test_relevance_accepts_anchor_from_source_linked_selected_path() -> None:
    task = _task(anchors=("MCP",))
    persisted = _persisted(task, [])
    persisted.brief.file_selection = FileSelection(
        origin=FileSelectionOrigin.INFERRED,
        repository_id=uuid4(),
        candidate_limit=30,
        items=(
            SelectedFile(
                path="src/chips/mcp/server.py",
                source_commit_ids=("a" * 40,),
            ),
        ),
    )

    assert_brief_relevance(task, persisted)


def test_relevance_is_noop_without_declared_anchors() -> None:
    task = _task(anchors=())
    assert_brief_relevance(task, _persisted(task, []))


def test_task_rejects_blank_or_duplicate_relevance_anchors() -> None:
    with pytest.raises(ValueError, match="brief_relevance_anchors"):
        _task(anchors=("ContextBrief", " contextbrief "))
    with pytest.raises(ValueError, match="brief_relevance_anchors"):
        _task(anchors=(" ",))
