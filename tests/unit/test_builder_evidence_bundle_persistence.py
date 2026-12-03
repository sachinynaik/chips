from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock
from uuid import uuid4

from chips.compiler.brief_snapshot import CONTEXT_BRIEF_SNAPSHOT_SCHEMA_VERSION
from chips.compiler.builder import BriefBuilder
from chips.compiler.evidence_bundle_persistence import evidence_bundle_to_payload
from chips.compiler.models import ContextBrief, EvidenceBundle, EvidenceItem, RetrievedItems


def test_persist_writes_the_lossless_evidence_bundle_payload() -> None:
    conn = MagicMock()
    bundle = EvidenceBundle(
        bundle_id=uuid4(),
        evidence=[
            EvidenceItem(
                evidence_id="find:abc123",
                kind="finding",
                label="race finding",
                text="Concurrent checkout path.",
                weight=0.8,
            )
        ],
    )
    brief = ContextBrief(
        brief_id=bundle.bundle_id,
        task="fix checkout",
        scope=None,
        generated_at=datetime.now(timezone.utc),
        latency_ms=1,
        task_kind="bugfix",
        retrieved=RetrievedItems(),
        ranked_signals=[],
        hard_constraints=[],
        compressed_context="context",
        evidence_bundle=bundle,
    )

    BriefBuilder(conn, MagicMock(), MagicMock())._persist(brief)

    statement, params = conn.execute.call_args.args
    columns_sql = statement.partition("INSERT INTO cortex_briefs (")[2].partition(") VALUES")[0]
    columns = [column.strip() for column in columns_sql.split(",")]
    assert columns[-2:] == ["evidence_bundle", "brief_snapshot"]

    evidence_bundle_position = columns.index("evidence_bundle")
    snapshot_position = columns.index("brief_snapshot")
    assert json.loads(params[evidence_bundle_position]) == evidence_bundle_to_payload(bundle)
    assert snapshot_position == len(params) - 1
    snapshot = json.loads(params[snapshot_position])
    assert snapshot["schema_version"] == CONTEXT_BRIEF_SNAPSHOT_SCHEMA_VERSION
    assert snapshot["brief_id"] == str(brief.brief_id)
    conn.commit.assert_called_once_with()
