from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest

from chips.compiler.brief_snapshot import context_brief_to_snapshot
from chips.compiler.brief_snapshot_repository import (
    ForwardBriefSnapshot,
    BriefSnapshotRepository,
    BriefSnapshotUnavailableError,
)
from chips.compiler.models import ContextBrief, RankedSignal, RetrievedItems, SourceStatus


def _brief(*, brief_id: UUID | None = None, tenant_id: str | None = "tenant-a") -> ContextBrief:
    return ContextBrief(
        brief_id=brief_id or uuid4(),
        task="Resolve the persisted snapshot",
        scope="compiler",
        generated_at=datetime(2026, 9, 12, tzinfo=timezone.utc),
        latency_ms=42,
        task_kind="feature",
        retrieved=RetrievedItems(
            memories=[], files=[], symbols=[], traces=[], tests=[], diffs=[]
        ),
        ranked_signals=[
            RankedSignal(
                item_id="memory-1",
                item_type="memory",
                score=0.9,
                signal_breakdown={"semantic": 0.9},
            )
        ],
        hard_constraints=["MUST use the original snapshot"],
        compressed_context="persisted context",
        tenant_id=tenant_id,
        data_sources={
            "memory": SourceStatus(status="available", detail="ready", checked_at=None),
        },
        compression_trace={"kept": ["memory-1"]},
        forbidden_edits=[],
        allowed_edits=[],
        governor_decision={"triggered": False},
    )


_MISSING = object()


def _repository_for(snapshot: object = _MISSING) -> tuple[BriefSnapshotRepository, Mock, Mock]:
    cursor = Mock()
    cursor.fetchone.return_value = None if snapshot is _MISSING else (snapshot,)
    connection = Mock()
    connection.execute.return_value = cursor
    return BriefSnapshotRepository(connection), connection, cursor


@pytest.mark.parametrize(
    ("tenant_id", "row", "expected"),
    [
        (None, (True,), True),
        ("tenant-a", (False,), False),
        ("tenant-a", None, False),
    ],
)
def test_has_snapshot_for_tenant_checks_presence_without_decoding(
    tenant_id: str | None, row: tuple[bool] | None, expected: bool
) -> None:
    brief = _brief(tenant_id=tenant_id)
    cursor = Mock()
    cursor.fetchone.return_value = row
    connection = Mock()
    connection.execute.return_value = cursor

    actual = BriefSnapshotRepository(connection).has_snapshot_for_tenant(
        brief.brief_id, tenant_id
    )

    assert actual is expected
    statement, params = connection.execute.call_args.args
    assert "brief_snapshot IS NOT NULL" in statement
    if tenant_id is None:
        assert "tenant_id IS NULL" in statement
        assert params == (str(brief.brief_id),)
    else:
        assert "tenant_id = %s" in statement
        assert params == (str(brief.brief_id), tenant_id)
    connection.commit.assert_not_called()


def test_get_for_tenant_decodes_matching_non_null_tenant_snapshot() -> None:
    expected = _brief()
    repository, connection, _ = _repository_for(context_brief_to_snapshot(expected))

    actual = repository.get_for_tenant(expected.brief_id, "tenant-a")

    assert actual == expected
    statement, params = connection.execute.call_args.args
    assert statement == (
        "SELECT brief_snapshot FROM cortex_briefs "
        "WHERE brief_id = %s AND tenant_id = %s"
    )
    assert params == (str(expected.brief_id), "tenant-a")
    connection.execute.assert_called_once()
    connection.commit.assert_not_called()


def test_get_for_tenant_uses_is_null_without_tenant_bind() -> None:
    expected = _brief(tenant_id=None)
    repository, connection, _ = _repository_for(context_brief_to_snapshot(expected))

    actual = repository.get_for_tenant(expected.brief_id, None)

    assert actual == expected
    statement, params = connection.execute.call_args.args
    assert statement == (
        "SELECT brief_snapshot FROM cortex_briefs "
        "WHERE brief_id = %s AND tenant_id IS NULL"
    )
    assert params == (str(expected.brief_id),)
    connection.execute.assert_called_once()
    connection.commit.assert_not_called()


@pytest.mark.parametrize("snapshot", [_MISSING, None])
def test_get_for_tenant_fails_closed_for_missing_row_or_null_snapshot(snapshot: object) -> None:
    brief = _brief()
    repository, connection, _ = _repository_for(snapshot)

    with pytest.raises(BriefSnapshotUnavailableError):
        repository.get_for_tenant(brief.brief_id, brief.tenant_id)

    connection.execute.assert_called_once()
    connection.commit.assert_not_called()


def test_get_for_tenant_chains_malformed_snapshot_failure() -> None:
    brief = _brief()
    repository, connection, _ = _repository_for({"schema_version": 999})

    with pytest.raises(BriefSnapshotUnavailableError) as raised:
        repository.get_for_tenant(brief.brief_id, brief.tenant_id)

    assert isinstance(raised.value.__cause__, ValueError)
    connection.execute.assert_called_once()
    connection.commit.assert_not_called()


def test_get_for_tenant_rejects_decoded_brief_id_mismatch() -> None:
    requested = _brief()
    stored = _brief(tenant_id=requested.tenant_id)
    repository, connection, _ = _repository_for(context_brief_to_snapshot(stored))

    with pytest.raises(BriefSnapshotUnavailableError, match="brief identity"):
        repository.get_for_tenant(requested.brief_id, requested.tenant_id)

    connection.execute.assert_called_once()
    connection.commit.assert_not_called()


def test_get_for_tenant_rejects_decoded_tenant_mismatch() -> None:
    requested = _brief(tenant_id="tenant-a")
    stored = _brief(brief_id=requested.brief_id, tenant_id="tenant-b")
    repository, connection, _ = _repository_for(context_brief_to_snapshot(stored))

    with pytest.raises(BriefSnapshotUnavailableError, match="tenant identity"):
        repository.get_for_tenant(requested.brief_id, requested.tenant_id)

    connection.execute.assert_called_once()
    connection.commit.assert_not_called()


def test_get_forward_for_tenant_reads_snapshot_and_immutable_compiler_revision() -> None:
    expected = _brief()
    cursor = Mock()
    cursor.fetchone.return_value = (context_brief_to_snapshot(expected), "a" * 40)
    connection = Mock()
    connection.execute.return_value = cursor
    repository = BriefSnapshotRepository(connection)

    actual = repository.get_forward_for_tenant(expected.brief_id, "tenant-a")

    assert actual == ForwardBriefSnapshot(brief=expected, compiler_revision="a" * 40)
    statement, params = connection.execute.call_args.args
    assert statement == (
        "SELECT brief_snapshot, forward_compiler_revision FROM cortex_briefs "
        "WHERE brief_id = %s AND tenant_id = %s"
    )
    assert params == (str(expected.brief_id), "tenant-a")


@pytest.mark.parametrize("compiler_revision", [None, "", "not-a-sha"])
def test_get_forward_for_tenant_fails_closed_when_compiler_provenance_is_missing_or_invalid(
    compiler_revision: str | None,
) -> None:
    brief = _brief()
    cursor = Mock()
    cursor.fetchone.return_value = (context_brief_to_snapshot(brief), compiler_revision)
    connection = Mock()
    connection.execute.return_value = cursor

    with pytest.raises(BriefSnapshotUnavailableError, match="compiler provenance"):
        BriefSnapshotRepository(connection).get_forward_for_tenant(brief.brief_id, "tenant-a")


def test_get_forward_for_tenant_fails_closed_for_non_mapping_snapshot_payload() -> None:
    brief = _brief()
    cursor = Mock()
    cursor.fetchone.return_value = ("not-json-object", "a" * 40)
    connection = Mock()
    connection.execute.return_value = cursor

    with pytest.raises(BriefSnapshotUnavailableError, match="malformed"):
        BriefSnapshotRepository(connection).get_forward_for_tenant(brief.brief_id, "tenant-a")


def test_record_forward_compiler_revision_is_idempotent_and_cannot_overwrite_existing_value() -> None:
    brief = _brief()
    cursor = Mock()
    cursor.fetchone.return_value = ("a" * 40,)
    connection = Mock()
    connection.execute.return_value = cursor
    repository = BriefSnapshotRepository(connection)

    repository.record_forward_compiler_revision(brief.brief_id, "tenant-a", "a" * 40)

    statement, params = connection.execute.call_args.args
    assert "forward_compiler_revision" in statement
    assert "brief_snapshot IS NOT NULL" in statement
    assert params == ("a" * 40, str(brief.brief_id), "tenant-a", "a" * 40)
    connection.commit.assert_called_once()


def test_materialize_legacy_snapshot_writes_only_a_valid_empty_snapshot() -> None:
    brief = _brief()
    snapshot = context_brief_to_snapshot(brief)
    snapshot["schema_version"] = 1
    cursor = Mock()
    cursor.fetchone.return_value = (str(brief.brief_id),)
    connection = Mock()
    connection.execute.return_value = cursor

    BriefSnapshotRepository(connection).materialize_legacy_snapshot(
        brief.brief_id, "tenant-a", snapshot
    )

    statement, parameters = connection.execute.call_args.args
    assert "brief_snapshot IS NULL" in statement
    assert parameters[1:] == (str(brief.brief_id), "tenant-a")
    connection.commit.assert_called_once()
