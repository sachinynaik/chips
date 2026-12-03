from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from psycopg import sql as psycopg_sql

from chips.compiler.constraint_retire_suggestion_repository import (
    ConstraintRetireSuggestionRepository,
)
from chips.compiler.models import QueuedConstraintRetireSuggestion


def test_enqueue_many_inserts_and_deduplicates_ids():
    conn = MagicMock()
    constraint_id = uuid.uuid4()
    source_outcome_id = uuid.uuid4()
    source_brief_id = uuid.uuid4()

    no_existing = MagicMock()
    no_existing.fetchone.return_value = None
    active_constraint = MagicMock()
    active_constraint.fetchone.return_value = (str(constraint_id),)
    inserted = MagicMock()
    inserted.fetchone.return_value = (str(uuid.uuid4()),)
    conn.execute.side_effect = [no_existing, active_constraint, inserted]

    result = ConstraintRetireSuggestionRepository(conn).enqueue_many(
        source_brief_outcome_id=source_outcome_id,
        source_brief_id=source_brief_id,
        constraint_ids=[constraint_id, constraint_id],
        tenant_id="t1",
        accepted_hypothesis_id="strong",
    )

    assert len(result) == 1
    assert conn.execute.call_count == 3


def test_enqueue_many_returns_existing_suggestion_without_insert():
    conn = MagicMock()
    existing_id = str(uuid.uuid4())
    existing = MagicMock()
    existing.fetchone.return_value = (existing_id,)
    conn.execute.side_effect = [existing]

    result = ConstraintRetireSuggestionRepository(conn).enqueue_many(
        source_brief_outcome_id=uuid.uuid4(),
        source_brief_id=uuid.uuid4(),
        constraint_ids=[uuid.uuid4()],
        tenant_id="t1",
    )

    assert result == [uuid.UUID(existing_id)]
    assert conn.execute.call_count == 1


def test_enqueue_many_raises_when_constraint_is_not_active():
    conn = MagicMock()
    no_existing = MagicMock()
    no_existing.fetchone.return_value = None
    missing_constraint = MagicMock()
    missing_constraint.fetchone.return_value = None
    conn.execute.side_effect = [no_existing, missing_constraint]

    with pytest.raises(ValueError, match="active constraint not found"):
        ConstraintRetireSuggestionRepository(conn).enqueue_many(
            source_brief_outcome_id=uuid.uuid4(),
            source_brief_id=uuid.uuid4(),
            constraint_ids=[uuid.uuid4()],
            tenant_id="t1",
        )


def test_list_maps_joined_rows():
    conn = MagicMock()
    row = (
        str(uuid.uuid4()),
        "t1",
        str(uuid.uuid4()),
        str(uuid.uuid4()),
        str(uuid.uuid4()),
        "strong",
        "pending",
        datetime(2026, 8, 8, tzinfo=timezone.utc),
        None,
        "known_issue",
        "avoid double decrement",
        {"path": "src/pay.py"},
        {"status": "good", "reason": "stable_through_window"},
    )
    conn.execute.return_value.fetchall.return_value = [row]

    result = ConstraintRetireSuggestionRepository(conn).list(
        tenant_id="t1",
        verifier_status="good",
    )

    assert len(result) == 1
    suggestion = result[0]
    assert isinstance(suggestion, QueuedConstraintRetireSuggestion)
    assert suggestion.constraint_text == "avoid double decrement"
    query = conn.execute.call_args[0][0]
    assert isinstance(query, psycopg_sql.Composed)
    assert "verifier_outcome ->> 'status' = %s" in str(query)


def test_get_maps_joined_row():
    conn = MagicMock()
    suggestion_id = uuid.uuid4()
    row = (
        str(suggestion_id),
        "t1",
        str(uuid.uuid4()),
        str(uuid.uuid4()),
        str(uuid.uuid4()),
        "strong",
        "pending",
        datetime(2026, 8, 8, tzinfo=timezone.utc),
        None,
        "known_issue",
        "avoid double decrement",
        {"path": "src/pay.py"},
        {"status": "good", "reason": "stable_through_window"},
    )
    conn.execute.return_value.fetchone.return_value = row

    result = ConstraintRetireSuggestionRepository(conn).get(suggestion_id, tenant_id="t1")

    assert result is not None
    assert isinstance(result, QueuedConstraintRetireSuggestion)
    assert result.id == suggestion_id
    query, params = conn.execute.call_args.args
    assert isinstance(query, psycopg_sql.Composed)
    assert "s.id = %s" in str(query)
    assert "s.tenant_id = %s" in str(query)
    assert params == (str(suggestion_id), "t1")


def test_get_returns_none_when_suggestion_is_missing():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None

    result = ConstraintRetireSuggestionRepository(conn).get(uuid.uuid4(), tenant_id="t1")

    assert result is None


def test_review_retired_updates_constraint_and_suggestion():
    conn = MagicMock()
    suggestion_id = uuid.uuid4()
    constraint_id = str(uuid.uuid4())
    update = MagicMock()
    update.fetchone.return_value = (constraint_id,)
    conn.execute.return_value = update

    reviewed = ConstraintRetireSuggestionRepository(conn).review(
        suggestion_id,
        resolution="retired",
        tenant_id="t1",
    )

    assert reviewed is True
    conn.execute.assert_called_once()
    query, params = conn.execute.call_args.args
    assert isinstance(query, psycopg_sql.Composed)
    assert "WITH eligible_suggestion AS" in str(query)
    assert "FOR UPDATE" in str(query)
    assert "UPDATE cortex_constraints c" in str(query)
    assert "c.status = 'active'" in str(query)
    assert "c.tenant_id = %s" in str(query)
    assert "s.constraint_id = retired.id" in str(query)
    assert "s.status = 'pending'" in str(query)
    assert params == (str(suggestion_id), "t1", "t1", str(suggestion_id))
    conn.commit.assert_called_once()


def test_review_returns_false_when_suggestion_is_not_pending():
    conn = MagicMock()
    suggestion_id = uuid.uuid4()
    update = MagicMock()
    update.fetchone.return_value = None
    conn.execute.side_effect = [update]

    reviewed = ConstraintRetireSuggestionRepository(conn).review(
        suggestion_id,
        resolution="dismissed",
        tenant_id="t1",
    )

    assert reviewed is False
    query, params = conn.execute.call_args.args
    assert isinstance(query, psycopg_sql.Composed)
    assert "SET status = %s, reviewed_at = now()" in str(query)
    assert "id = %s" in str(query)
    assert "s.tenant_id = %s" in str(query)
    assert "s.status = 'pending'" in str(query)
    assert "RETURNING s.constraint_id" in str(query)
    assert params == ("dismissed", str(suggestion_id), "t1")
    conn.commit.assert_called_once()


# ── F2: a suggestion may target and show only its own tenant's constraint ──

def _render(query) -> str:
    text = query.as_string(None) if hasattr(query, "as_string") else str(query)
    return " ".join(text.split())


def test_enqueue_checks_the_constraint_inside_the_callers_tenant():
    conn = MagicMock()
    no_existing = MagicMock(**{"fetchone.return_value": None})
    no_constraint = MagicMock(**{"fetchone.return_value": None})
    conn.execute.side_effect = [no_existing, no_constraint]

    with pytest.raises(ValueError, match="active constraint not found"):
        ConstraintRetireSuggestionRepository(conn).enqueue_many(
            source_brief_outcome_id=uuid.uuid4(), source_brief_id=uuid.uuid4(),
            constraint_ids=[uuid.uuid4()], tenant_id="tenant-a",
        )
    probe_sql, probe_params = conn.execute.call_args_list[1][0]
    assert "tenant_id IS NOT DISTINCT FROM %s" in _render(probe_sql)
    assert probe_params[-1] == "tenant-a"


@pytest.mark.parametrize("method", ["get", "list"])
def test_reads_join_constraints_only_within_the_suggestion_tenant(method):
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    conn.execute.return_value.fetchall.return_value = []
    repo = ConstraintRetireSuggestionRepository(conn)
    if method == "get":
        repo.get(uuid.uuid4(), tenant_id="tenant-a")
    else:
        repo.list(status="pending", tenant_id="tenant-a")
    rendered = _render(conn.execute.call_args[0][0])
    assert "c.id = s.constraint_id AND c.tenant_id IS NOT DISTINCT FROM s.tenant_id" in rendered


def test_retire_updates_only_a_constraint_in_the_suggestion_tenant():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    ConstraintRetireSuggestionRepository(conn).review(
        uuid.uuid4(), resolution="retired", tenant_id=None,
    )
    rendered = _render(conn.execute.call_args_list[0][0][0])
    assert "c.tenant_id IS NOT DISTINCT FROM eligible.tenant_id" in rendered
