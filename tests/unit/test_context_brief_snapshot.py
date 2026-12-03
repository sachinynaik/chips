from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import pytest

from chips.compiler.brief_snapshot import (
    context_brief_from_snapshot,
    context_brief_to_snapshot,
)
from chips.compiler.file_selection import FileSelection, FileSelectionOrigin, SelectedFile
from chips.compiler.models import (
    ContextBrief,
    EvidenceBundle,
    EvidenceItem,
    RankedSignal,
    RetrievedItems,
    SourceStatus,
)


def _brief(*, evidence_bundle: EvidenceBundle | None = None) -> ContextBrief:
    return ContextBrief(
        brief_id=UUID("12345678-1234-5678-1234-567812345678"),
        task="Repair checkout ordering",
        scope="payments.checkout",
        generated_at=datetime(2026, 9, 12, 9, 30, tzinfo=UTC),
        latency_ms=42,
        task_kind="bug_fix",
        retrieved=RetrievedItems(
            memories=[{"id": "mem:1", "facts": ["payment"]}],
            files=["src/payments.py"],
            symbols=["process_payment"],
            traces=[{"trace_id": "trace-1", "status": "error"}],
            tests=["tests/test_payments.py"],
            diffs=[{"commit": "abc123", "paths": ["src/payments.py"]}],
        ),
        ranked_signals=[
            RankedSignal(
                item_id="mem:1",
                item_type="memory",
                score=0.9,
                signal_breakdown={"semantic": 0.7, "recency": 0.2},
            )
        ],
        hard_constraints=["INVARIANT: payment precedes inventory"],
        compressed_context="payment evidence",
        tenant_id="tenant-a",
        data_sources={
            "runtime": SourceStatus(
                status="available",
                detail="collector reachable",
                checked_at=datetime(2026, 9, 12, 9, 31, tzinfo=UTC),
            )
        },
        schema_version=3,
        compression_trace={"original": ["mem:1"], "dropped": []},
        forbidden_edits=["src/payments.py:legacy"],
        allowed_edits=["src/payments.py"],
        governor_decision={"triggered": False, "reason": "within_budget"},
        file_selection=FileSelection(
            origin=FileSelectionOrigin.INFERRED,
            repository_id=UUID("81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa"),
            candidate_limit=30,
            items=(
                SelectedFile(
                    path="src/payments.py",
                    source_commit_ids=("sha-payment", "sha-inventory"),
                ),
            ),
        ),
        evidence_bundle=evidence_bundle,
    )


def _bundle() -> EvidenceBundle:
    return EvidenceBundle(
        bundle_id=UUID("12345678-1234-5678-1234-567812345678"),
        constraints=[
            EvidenceItem(
                evidence_id="con:1",
                kind="constraint",
                label="payment ordering",
                text="Payment must precede inventory",
                weight=1.0,
                constraint_kind="invariant",
                target={"symbol": "process_payment"},
                refs={"rule": "payment-1"},
            )
        ],
        evidence=[
            EvidenceItem(
                evidence_id="mem:1",
                kind="memory",
                label="previous incident",
                text="Inventory raced payment",
                weight=0.5,
                refs={"memory_id": "1"},
            )
        ],
    )


def test_context_brief_snapshot_round_trips_every_field() -> None:
    brief = _brief(evidence_bundle=_bundle())

    snapshot = context_brief_to_snapshot(brief)
    restored = context_brief_from_snapshot(snapshot)

    assert restored == brief
    assert snapshot["schema_version"] == 2
    assert snapshot["brief_id"] == str(brief.brief_id)
    assert snapshot["generated_at"] == brief.generated_at.isoformat()
    assert snapshot["evidence_bundle"]["bundle_id"] == str(brief.brief_id)


def test_context_brief_snapshot_round_trips_not_provided_source_status() -> None:
    brief = _brief()
    brief.data_sources["file_signals"] = SourceStatus(
        status="not_provided",
        detail="no caller-supplied files or inferred candidates",
    )

    restored = context_brief_from_snapshot(context_brief_to_snapshot(brief))

    assert restored.data_sources["file_signals"].status == "not_provided"


def test_context_brief_snapshot_is_deterministic_for_equivalent_mapping_state() -> None:
    left = _brief()
    right = _brief()
    right.retrieved.memories = [{"facts": ["payment"], "id": "mem:1"}]
    right.ranked_signals[0].signal_breakdown = {"recency": 0.2, "semantic": 0.7}
    right.governor_decision = {"reason": "within_budget", "triggered": False}

    assert context_brief_to_snapshot(left) == context_brief_to_snapshot(right)


def test_context_brief_snapshot_v1_decodes_with_unavailable_file_selection() -> None:
    payload = context_brief_to_snapshot(_brief())
    payload["schema_version"] = 1
    payload.pop("file_selection")

    restored = context_brief_from_snapshot(payload)

    assert restored.file_selection.origin is FileSelectionOrigin.UNAVAILABLE
    assert restored.file_selection.items == ()


def test_context_brief_snapshot_rejects_unsafe_selected_file_path() -> None:
    payload = context_brief_to_snapshot(_brief())
    payload["file_selection"]["items"][0]["path"] = "../secret"

    with pytest.raises(ValueError, match="invalid repository path"):
        context_brief_from_snapshot(payload)


def test_context_brief_snapshot_rejects_blank_selected_file_source() -> None:
    payload = context_brief_to_snapshot(_brief())
    payload["file_selection"]["items"][0]["source_commit_ids"] = [""]

    with pytest.raises(ValueError, match="nonblank source_commit_ids"):
        context_brief_from_snapshot(payload)


def test_context_brief_snapshot_round_trips_empty_optional_layers() -> None:
    brief = ContextBrief(
        brief_id=UUID("87654321-4321-8765-4321-876543218765"),
        task="Inspect",
        scope=None,
        generated_at=datetime(2026, 9, 12, 10, 0, tzinfo=UTC),
        latency_ms=0,
        task_kind="inspection",
        retrieved=RetrievedItems(),
        ranked_signals=[],
        hard_constraints=[],
        compressed_context="",
    )

    assert context_brief_from_snapshot(context_brief_to_snapshot(brief)) == brief


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda payload: payload.__setitem__("schema_version", 3), "schema_version"),
        (lambda payload: payload.__setitem__("brief_id", "not-a-uuid"), "brief_id"),
        (lambda payload: payload.__setitem__("generated_at", "not-a-datetime"), "generated_at"),
        (lambda payload: payload.pop("task"), "task"),
        (lambda payload: payload.__setitem__("retrieved", []), "retrieved"),
        (lambda payload: payload.__setitem__("ranked_signals", {}), "ranked_signals"),
        (lambda payload: payload["data_sources"].__setitem__("runtime", {"status": "bogus"}), "source"),
        (lambda payload: payload.__setitem__("evidence_bundle", {"schema_version": 1}), "evidence bundle"),
    ],
)
def test_context_brief_snapshot_rejects_malformed_payload(
    mutate: object, message: str
) -> None:
    payload = context_brief_to_snapshot(_brief(evidence_bundle=_bundle()))
    mutate(payload)  # type: ignore[operator]

    with pytest.raises(ValueError, match=message):
        context_brief_from_snapshot(payload)


def test_context_brief_snapshot_rejects_evidence_bundle_of_another_brief() -> None:
    payload = context_brief_to_snapshot(_brief(evidence_bundle=_bundle()))
    payload["evidence_bundle"]["bundle_id"] = "87654321-4321-8765-4321-876543218765"

    with pytest.raises(ValueError, match="bundle_id must match brief_id"):
        context_brief_from_snapshot(payload)


# ── F1: caller-pinned files without a clean revision must still round-trip ──

def test_context_brief_snapshot_round_trips_explicit_file_selection_without_revision():
    from dataclasses import replace

    from chips.compiler.file_selection import explicit_file_selection

    brief = replace(_brief(), file_selection=explicit_file_selection(["src/x.py"], repository_id=None))
    restored = context_brief_from_snapshot(context_brief_to_snapshot(brief))

    assert restored.file_selection == brief.file_selection
    assert restored.file_selection.items[0].source_commit_ids == ()


def test_inferred_selection_still_requires_source_commit_ids():
    from dataclasses import replace

    brief = replace(
        _brief(),
        file_selection=FileSelection(
            origin=FileSelectionOrigin.INFERRED,
            repository_id=UUID("81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa"),
            candidate_limit=5,
            items=(SelectedFile(path="src/x.py", source_commit_ids=("abc",)),),
        ),
    )
    snapshot = context_brief_to_snapshot(brief)
    snapshot["file_selection"]["items"][0]["source_commit_ids"] = []
    with pytest.raises(ValueError, match="nonblank source_commit_ids"):
        context_brief_from_snapshot(snapshot)


def test_explicit_selection_rejects_blank_source_commit_ids():
    from dataclasses import replace

    from chips.compiler.file_selection import explicit_file_selection

    brief = replace(_brief(), file_selection=explicit_file_selection(["src/x.py"], repository_id=None))
    snapshot = context_brief_to_snapshot(brief)
    snapshot["file_selection"]["items"][0]["source_commit_ids"] = [" "]
    with pytest.raises(ValueError, match="nonblank source_commit_ids"):
        context_brief_from_snapshot(snapshot)
