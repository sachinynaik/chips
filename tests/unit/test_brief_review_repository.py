from datetime import datetime, timezone
from unittest.mock import MagicMock
from uuid import uuid4

from chips.compiler.brief_review_repository import BriefReviewRepository
from chips.compiler.models import BriefReview


def _review(brief_id):
    return BriefReview(
        brief_id=brief_id,
        reviewer="codex",
        verdict="useful",
        relevance=5,
        completeness=4,
        clarity=5,
        constraint_safety=5,
        cited_evidence_ids=("find:abc",),
    )


def test_record_persists_advisory_review_without_outcome_or_learning_columns() -> None:
    brief_id = uuid4()
    created_at = datetime.now(timezone.utc)
    conn = MagicMock()
    conn.execute.side_effect = [
        MagicMock(fetchone=MagicMock(return_value=("tenant-x",))),
        MagicMock(fetchone=MagicMock(return_value=None)),
        MagicMock(fetchone=MagicMock(return_value=(created_at,))),
    ]

    recorded = BriefReviewRepository(conn).record(
        _review(brief_id), tenant_id="tenant-x", idempotency_key="review-1"
    )

    assert recorded.brief_id == brief_id
    assert recorded.reviewer == "codex"
    assert not recorded.deduplicated
    insert_sql = conn.execute.call_args_list[1].args[0]
    assert "cortex_brief_reviews" in insert_sql
    assert "cortex_brief_outcomes" not in insert_sql
    conn.commit.assert_called_once()


def test_record_stores_the_review_under_the_briefs_tenant_when_caller_omits_it() -> None:
    # F3: a review of a tenanted brief used to be stored untenanted.
    brief_id = uuid4()
    created_at = datetime.now(timezone.utc)
    conn = MagicMock()
    conn.execute.side_effect = [
        MagicMock(fetchone=MagicMock(return_value=("tenant-x",))),
        MagicMock(fetchone=MagicMock(return_value=(created_at,))),
    ]

    recorded = BriefReviewRepository(conn).record(_review(brief_id))

    insert_sql, insert_params = conn.execute.call_args_list[1].args
    assert "INSERT INTO cortex_brief_reviews" in insert_sql
    assert insert_params[2] == "tenant-x"
    assert recorded.tenant_id == "tenant-x"


def test_record_returns_existing_review_for_idempotency_retry() -> None:
    brief_id = uuid4()
    existing_id = uuid4()
    created_at = datetime.now(timezone.utc)
    conn = MagicMock()
    conn.execute.side_effect = [
        MagicMock(fetchone=MagicMock(return_value=("tenant-x",))),
        MagicMock(fetchone=MagicMock(return_value=(str(existing_id), created_at))),
    ]

    recorded = BriefReviewRepository(conn).record(
        _review(brief_id), tenant_id="tenant-x", idempotency_key="review-1"
    )

    assert recorded.review_id == existing_id
    assert recorded.deduplicated
    conn.commit.assert_not_called()
