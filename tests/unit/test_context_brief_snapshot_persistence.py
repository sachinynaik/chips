from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from chips.compiler.brief_snapshot import context_brief_to_snapshot
from chips.compiler.builder import BriefBuilder
from chips.compiler.models import (
    ContextBrief,
    EvidenceBundle,
    RankedSignal,
    RetrievedItems,
    SourceStatus,
)


def _brief() -> ContextBrief:
    brief_id = uuid4()
    return ContextBrief(
        brief_id=brief_id,
        task="Persist the complete brief",
        scope="compiler",
        generated_at=datetime(2026, 9, 12, tzinfo=timezone.utc),
        latency_ms=42,
        task_kind="feature",
        retrieved=RetrievedItems(
            memories=[{"id": "mem-1", "text": "prior finding"}],
            files=["src/chips/compiler/builder.py"],
            symbols=["BriefBuilder._persist"],
            traces=[{"trace_id": "trace-1"}],
            tests=["tests/unit/test_context_brief_snapshot_persistence.py"],
            diffs=[{"sha": "abc123"}],
        ),
        ranked_signals=[
            RankedSignal(
                item_id="mem-1",
                item_type="memory",
                score=0.9,
                signal_breakdown={"semantic": 0.9},
            )
        ],
        hard_constraints=["MUST persist losslessly"],
        compressed_context="Canonical context",
        tenant_id=None,
        data_sources={
            "memory": SourceStatus(status="available", detail="ready", checked_at=None),
        },
        compression_trace={"kept": ["mem-1"]},
        forbidden_edits=["Do not reconstruct old rows"],
        allowed_edits=["src/chips/compiler/builder.py"],
        governor_decision={"triggered": False},
        evidence_bundle=EvidenceBundle(
            bundle_id=brief_id,
            constraints=[],
            evidence=[],
        ),
    )


def _builder(connection: Mock) -> BriefBuilder:
    builder = object.__new__(BriefBuilder)
    builder._conn = connection
    return builder


def test_persist_writes_complete_canonical_snapshot() -> None:
    connection = Mock()
    brief = _brief()

    _builder(connection)._persist(brief)

    statement, params = connection.execute.call_args.args
    assert "brief_snapshot" in statement
    assert json.loads(params[-1]) == context_brief_to_snapshot(brief)
    connection.commit.assert_called_once_with()


def test_persist_does_not_mutate_database_when_snapshot_serialization_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = Mock()
    brief = _brief()

    def _fail_snapshot(_: ContextBrief) -> dict[str, object]:
        raise ValueError("snapshot cannot serialize")

    monkeypatch.setattr("chips.compiler.builder.context_brief_to_snapshot", _fail_snapshot)

    with pytest.raises(ValueError, match="snapshot cannot serialize"):
        _builder(connection)._persist(brief)

    connection.execute.assert_not_called()
    connection.commit.assert_not_called()
