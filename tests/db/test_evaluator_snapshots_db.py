"""E2: evaluator file-selection overrides are append-only derived rows, never in-place edits."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
import pytest

from chips.compiler.brief_snapshot_repository import BriefSnapshotRepository
from chips.compiler.builder import BriefBuilder
from chips.compiler.file_selection import explicit_file_selection
from chips.compiler.models import ContextBrief, EvidenceBundle, RetrievedItems
from chips.evaluation.evaluator_snapshots import EvaluatorSnapshotRepository

REVISION = "a" * 40
TENANT = "7d3f1f4e-2b1c-4c3a-9a51-6f0e2a8b9c10"  # cortex_briefs.tenant_id is a UUID column


def _persisted_brief(conn) -> ContextBrief:
    brief_id = uuid4()
    brief = ContextBrief(
        brief_id=brief_id,
        task=f"evaluator snapshot proof {brief_id}",
        scope=None,
        generated_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
        latency_ms=1,
        task_kind="bugfix",
        retrieved=RetrievedItems(),
        ranked_signals=[],
        hard_constraints=[],
        compressed_context="",
        tenant_id=TENANT,
        evidence_bundle=EvidenceBundle(bundle_id=brief_id, constraints=[], evidence=[]),
    )
    builder = object.__new__(BriefBuilder)
    builder._conn = conn
    builder._persist(brief)
    BriefSnapshotRepository(conn).record_forward_compiler_revision(brief_id, TENANT, REVISION)
    return brief


def _with_paths(brief: ContextBrief, *paths: str) -> ContextBrief:
    return replace(brief, file_selection=explicit_file_selection(
        paths, repository_id=None, source_commit_ids=(REVISION,),
    ))


def test_derived_selection_is_served_and_the_original_is_untouched(conn):
    original = _persisted_brief(conn)
    derived = _with_paths(original, "src/app/router.py")
    repository = EvaluatorSnapshotRepository(conn)

    repository.record_derived_snapshot(original.brief_id, TENANT, derived)

    served = repository.get_forward_for_tenant(original.brief_id, TENANT)
    assert served.brief.file_selection == derived.file_selection
    assert served.compiler_revision == REVISION
    assert BriefSnapshotRepository(conn).get_for_tenant(original.brief_id, TENANT) == original


def test_without_a_derived_row_the_original_is_served(conn):
    original = _persisted_brief(conn)

    served = EvaluatorSnapshotRepository(conn).get_forward_for_tenant(original.brief_id, TENANT)

    assert served.brief == original


@pytest.mark.parametrize("change", [
    {"task": "a different task"},
    {"generated_at": datetime(2026, 12, 1, tzinfo=timezone.utc)},
    {"scope": "other"},
])
def test_derived_snapshot_may_change_only_the_file_selection(conn, change):
    original = _persisted_brief(conn)
    derived = replace(_with_paths(original, "src/app/router.py"), **change)

    with pytest.raises(ValueError, match="only file_selection"):
        EvaluatorSnapshotRepository(conn).record_derived_snapshot(original.brief_id, TENANT, derived)


def test_rerecording_is_idempotent_but_a_different_selection_is_refused(conn):
    original = _persisted_brief(conn)
    repository = EvaluatorSnapshotRepository(conn)
    repository.record_derived_snapshot(original.brief_id, TENANT, _with_paths(original, "a.py"))

    repository.record_derived_snapshot(original.brief_id, TENANT, _with_paths(original, "a.py"))
    with pytest.raises(ValueError, match="already recorded"):
        repository.record_derived_snapshot(original.brief_id, TENANT, _with_paths(original, "b.py"))


def test_derived_rows_cannot_be_updated_or_deleted(conn):
    original = _persisted_brief(conn)
    EvaluatorSnapshotRepository(conn).record_derived_snapshot(
        original.brief_id, TENANT, _with_paths(original, "a.py"),
    )

    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        conn.execute(
            "UPDATE cortex_evaluator_brief_snapshots SET snapshot = '{}'::jsonb WHERE brief_id = %s",
            (str(original.brief_id),),
        )
    conn.rollback()
