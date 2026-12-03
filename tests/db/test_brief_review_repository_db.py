from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from chips.compiler.brief_review_repository import BriefReviewRepository
from chips.compiler.models import BriefReview


pytestmark = pytest.mark.timeout(180)


def _insert_brief(conn, brief_id, *, tenant_id: str) -> None:
    conn.execute(
        """
        INSERT INTO cortex_briefs (brief_id, task, generated_at, tenant_id)
        VALUES (%s, %s, %s, %s)
        """,
        (str(brief_id), "review task", datetime.now(timezone.utc), tenant_id),
    )
    conn.commit()


def _review(brief_id) -> BriefReview:
    return BriefReview(
        brief_id=brief_id,
        reviewer="codex",
        verdict="needs_revision",
        relevance=3,
        completeness=2,
        clarity=4,
        constraint_safety=5,
        cited_evidence_ids=("find:abc",),
        findings=("The brief omits the failing call path.",),
    )


def test_record_persists_an_advisory_review_without_an_outcome(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id, tenant_id=tenant_id)

    recorded = BriefReviewRepository(conn).record(
        _review(brief_id), tenant_id=tenant_id, idempotency_key="review-1"
    )

    row = conn.execute(
        """
        SELECT reviewer, verdict, relevance, completeness, clarity,
               constraint_safety, cited_evidence_ids, findings
        FROM cortex_brief_reviews
        WHERE id = %s
        """,
        (str(recorded.review_id),),
    ).fetchone()
    outcome_count = conn.execute(
        "SELECT count(*) FROM cortex_brief_outcomes WHERE brief_id = %s",
        (str(brief_id),),
    ).fetchone()[0]

    assert row == (
        "codex",
        "needs_revision",
        3,
        2,
        4,
        5,
        ["find:abc"],
        ["The brief omits the failing call path."],
    )
    assert outcome_count == 0


def test_record_is_idempotent_per_brief_and_key(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    repo = BriefReviewRepository(conn)

    first = repo.record(_review(brief_id), tenant_id=tenant_id, idempotency_key="review-1")
    second = repo.record(_review(brief_id), tenant_id=tenant_id, idempotency_key="review-1")

    count = conn.execute(
        "SELECT count(*) FROM cortex_brief_reviews WHERE brief_id = %s",
        (str(brief_id),),
    ).fetchone()[0]

    assert first.review_id == second.review_id
    assert not first.deduplicated
    assert second.deduplicated
    assert count == 1
