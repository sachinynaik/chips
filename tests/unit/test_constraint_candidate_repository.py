from __future__ import annotations

from uuid import uuid4
from unittest.mock import MagicMock

import pytest
from psycopg import sql

from chips.compiler.constraint_candidate_repository import ConstraintCandidateRepository
from chips.compiler.models import ConstraintCandidate


def _candidate(*, outcome_id=None) -> ConstraintCandidate:
    return ConstraintCandidate(
        claim="checkout race",
        mechanism="lock bypass",
        cited_evidence=["mem:1"],
        source_brief_id=uuid4(),
        source_hypothesis_id="checkout-race",
        tenant_id="tenant-a",
        scope="checkout",
        proposed_target={"path": "src/checkout.py"},
        source_brief_outcome_id=outcome_id,
    )


def test_enqueue_persists_source_outcome_provenance():
    candidate_id = uuid4()
    outcome_id = uuid4()
    candidate = _candidate(outcome_id=outcome_id)
    conn = MagicMock()
    source_outcome = MagicMock()
    source_outcome.fetchone.return_value = (
        str(candidate.source_brief_id),
        candidate.tenant_id,
    )
    existing = MagicMock()
    existing.fetchone.return_value = None
    inserted = MagicMock()
    inserted.fetchone.return_value = (str(candidate_id),)
    conn.execute.side_effect = [source_outcome, existing, inserted]

    recorded_id = ConstraintCandidateRepository(conn).enqueue(candidate)

    assert recorded_id == candidate_id
    sql, params = conn.execute.call_args_list[2].args
    assert "source_brief_outcome_id" in sql
    assert str(outcome_id) in params


def test_enqueue_backfills_missing_outcome_provenance_on_existing_candidate():
    candidate_id = uuid4()
    outcome_id = uuid4()
    candidate = _candidate(outcome_id=outcome_id)
    conn = MagicMock()
    source_outcome = MagicMock()
    source_outcome.fetchone.return_value = (
        str(candidate.source_brief_id),
        candidate.tenant_id,
    )
    existing = MagicMock()
    existing.fetchone.return_value = (str(candidate_id), None)
    update = MagicMock()
    conn.execute.side_effect = [source_outcome, existing, update]

    recorded_id = ConstraintCandidateRepository(conn).enqueue(candidate)

    assert recorded_id == candidate_id
    update_sql, update_params = conn.execute.call_args_list[2].args
    assert "source_brief_outcome_id" in update_sql
    assert update_params == (str(outcome_id), str(candidate_id))
    conn.commit.assert_called_once()


def test_enqueue_rejects_conflicting_existing_outcome_provenance():
    candidate = _candidate(outcome_id=uuid4())
    conn = MagicMock()
    source_outcome = MagicMock()
    source_outcome.fetchone.return_value = (
        str(candidate.source_brief_id),
        candidate.tenant_id,
    )
    existing = MagicMock()
    existing.fetchone.return_value = (str(uuid4()), str(uuid4()))
    conn.execute.side_effect = [source_outcome, existing]

    with pytest.raises(ValueError, match="candidate source outcome conflicts"):
        ConstraintCandidateRepository(conn).enqueue(candidate)

    conn.commit.assert_not_called()


def test_enqueue_rejects_source_outcome_from_another_brief():
    candidate = _candidate(outcome_id=uuid4())
    conn = MagicMock()
    source_outcome = MagicMock()
    source_outcome.fetchone.return_value = (str(uuid4()), candidate.tenant_id)
    conn.execute.side_effect = [source_outcome]

    with pytest.raises(ValueError, match="candidate source outcome must belong to its brief"):
        ConstraintCandidateRepository(conn).enqueue(candidate)

    conn.commit.assert_not_called()


def test_get_uses_composed_tenant_scoped_query_with_bound_parameters():
    candidate_id = uuid4()
    conn = MagicMock()
    result = MagicMock()
    result.fetchone.return_value = None
    conn.execute.return_value = result

    assert ConstraintCandidateRepository(conn).get(candidate_id, tenant_id="tenant-a") is None

    query, params = conn.execute.call_args.args
    assert isinstance(query, sql.Composed)
    assert params == (str(candidate_id), "tenant-a")
    assert "c.id = %s" in str(query)
    assert "c.tenant_id = %s" in str(query)


def test_list_uses_composed_static_filters_with_bound_tenant_parameters():
    conn = MagicMock()
    result = MagicMock()
    result.fetchall.return_value = []
    conn.execute.return_value = result

    assert ConstraintCandidateRepository(conn).list(
        scope="checkout",
        status="reviewed",
        tenant_id="tenant-a",
        verifier_status="failed",
    ) == []

    query, params = conn.execute.call_args.args
    assert isinstance(query, sql.Composed)
    assert params == ("reviewed", "checkout", "failed", "tenant-a")
    assert "c.status = %s" in str(query)
    assert "c.scope = %s" in str(query)
    assert "d.verifier_outcome ->> 'status' = %s" in str(query)
    assert "c.tenant_id = %s" in str(query)


def test_review_uses_composed_tenant_scoped_query_with_bound_parameters():
    candidate_id = uuid4()
    promoted_constraint_id = uuid4()
    conn = MagicMock()
    conn.execute.return_value.rowcount = 1

    assert ConstraintCandidateRepository(conn).review(
        candidate_id,
        resolution="promoted",
        promoted_constraint_id=promoted_constraint_id,
        tenant_id="tenant-a",
    )

    query, params = conn.execute.call_args.args
    assert isinstance(query, sql.Composed)
    assert params == (
        "promoted",
        str(promoted_constraint_id),
        str(candidate_id),
        "tenant-a",
        "promoted",
        str(promoted_constraint_id),
    )
    assert "id = %s" in str(query)
    assert "status = 'pending'" in str(query)
    assert "tenant_id = %s" in str(query)


def test_review_requires_the_promoted_constraint_to_be_active_and_candidate_owned():
    candidate_id = uuid4()
    promoted_constraint_id = uuid4()
    conn = MagicMock()
    conn.execute.return_value.rowcount = 1

    assert ConstraintCandidateRepository(conn).review(
        candidate_id,
        resolution="promoted",
        promoted_constraint_id=promoted_constraint_id,
    )

    query, params = conn.execute.call_args.args
    assert params == (
        "promoted",
        str(promoted_constraint_id),
        str(candidate_id),
        "promoted",
        str(promoted_constraint_id),
    )
    rendered = str(query)
    assert "EXISTS" in rendered
    assert "cortex_constraints" in rendered
    assert "status = 'active'" in rendered
    assert "IS NOT DISTINCT FROM" in rendered


@pytest.mark.parametrize(
    ("resolution", "promoted_constraint_id"),
    [
        ("promoted", None),
        ("dismissed", uuid4()),
        ("rejected", None),
        ("arbitrary", None),
    ],
)
def test_review_rejects_invalid_promotion_authority_inputs(
    resolution, promoted_constraint_id
):
    conn = MagicMock()

    with pytest.raises(ValueError, match="resolution|promoted"):
        ConstraintCandidateRepository(conn).review(
            uuid4(),
            resolution=resolution,
            promoted_constraint_id=promoted_constraint_id,
        )

    conn.execute.assert_not_called()


def test_review_accepts_dismissal_without_a_promoted_constraint():
    candidate_id = uuid4()
    conn = MagicMock()
    conn.execute.return_value.rowcount = 1

    assert ConstraintCandidateRepository(conn).review(
        candidate_id,
        resolution="dismissed",
    )

    _, params = conn.execute.call_args.args
    assert params == (
        "dismissed",
        None,
        str(candidate_id),
        "dismissed",
        None,
    )
