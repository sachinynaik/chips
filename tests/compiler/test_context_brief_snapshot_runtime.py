"""Opt-in PostgreSQL proof for lossless context brief snapshot persistence."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
import pytest

from chips.compiler.brief_snapshot_repository import BriefSnapshotRepository
from chips.compiler.builder import BriefBuilder
from chips.compiler.models import (
    ContextBrief,
    EvidenceBundle,
    RankedSignal,
    RetrievedItems,
    SourceStatus,
)


def _runtime_brief() -> ContextBrief:
    brief_id = uuid4()
    return ContextBrief(
        brief_id=brief_id,
        task=f"snapshot runtime proof {brief_id}",
        scope="runtime-proof",
        generated_at=datetime(2026, 9, 12, tzinfo=timezone.utc),
        latency_ms=42,
        task_kind="feature",
        retrieved=RetrievedItems(
            memories=[{"id": "memory-1", "text": "persist me"}],
            files=["src/chips/compiler/builder.py"],
            symbols=["BriefBuilder._persist"],
            traces=[{"trace_id": "trace-1"}],
            tests=["tests/compiler/test_context_brief_snapshot_runtime.py"],
            diffs=[{"sha": "abc123"}],
        ),
        ranked_signals=[
            RankedSignal(
                item_id="memory-1",
                item_type="memory",
                score=0.9,
                signal_breakdown={"semantic": 0.9},
            )
        ],
        hard_constraints=["MUST preserve the complete snapshot"],
        compressed_context="complete persisted context",
        tenant_id=str(uuid4()),
        data_sources={
            "memory": SourceStatus(status="available", detail="runtime", checked_at=None),
        },
        compression_trace={"kept": ["memory-1"]},
        forbidden_edits=["Do not reconstruct legacy columns"],
        allowed_edits=["src/chips/compiler/builder.py"],
        governor_decision={"triggered": False},
        evidence_bundle=EvidenceBundle(
            bundle_id=brief_id,
            constraints=[],
            evidence=[],
        ),
    )


def test_context_brief_snapshot_round_trip_through_real_postgres() -> None:
    runtime_url = os.environ.get("CHIPS_RUNTIME_DB_URL")
    if not runtime_url:
        pytest.skip("CHIPS_RUNTIME_DB_URL is required for the PostgreSQL snapshot runtime proof")

    brief = _runtime_brief()
    connection = psycopg.connect(runtime_url)
    builder = object.__new__(BriefBuilder)
    builder._conn = connection
    primary_failure: Exception | None = None
    try:
        builder._persist(brief)

        resolved = BriefSnapshotRepository(connection).get_for_tenant(
            brief.brief_id, brief.tenant_id
        )

        assert resolved == brief
    except Exception as exc:
        primary_failure = exc
        raise
    finally:
        cleanup_failure: Exception | None = None
        try:
            connection.rollback()
            connection.execute(
                "DELETE FROM cortex_briefs WHERE brief_id = %s", (str(brief.brief_id),)
            )
            connection.commit()
        except Exception as exc:
            cleanup_failure = exc
        finally:
            try:
                connection.close()
            except Exception as exc:
                if cleanup_failure is None:
                    cleanup_failure = exc
        if primary_failure is None and cleanup_failure is not None:
            raise cleanup_failure
