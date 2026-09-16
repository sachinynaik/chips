from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from chips.compiler.decision_log_repository import DecisionLogRepository
from chips.compiler.constraint_candidate_repository import ConstraintCandidateRepository
from chips.compiler.constraint_repository import ConstraintRepository
from chips.compiler.models import ConstraintCandidate
from chips.mcp.tools.hypotheses import review_constraint_candidate
from chips.verifier.verifier import Verifier

pytestmark = pytest.mark.timeout(180)

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _candidate(
    *,
    brief_id: str | None = None,
    hypothesis_id: str = "h1",
    tenant_id: str = "t1",
) -> ConstraintCandidate:
    return ConstraintCandidate(
        claim="avoid bypassing lock",
        mechanism="race on checkout path",
        cited_evidence=["mem:1", "find:abc"],
        source_brief_id=UUID(brief_id) if brief_id else uuid4(),
        source_hypothesis_id=hypothesis_id,
        tenant_id=tenant_id,
        scope="checkout",
        proposed_kind="known_issue",
        proposed_target={"path": "src/pay.py", "symbol": "checkout.pay"},
    )


def _insert_brief(
    conn,
    brief_id: UUID,
    *,
    tenant_id: str,
    edited_files: list[str] | None = None,
    generated_at: datetime = T0,
) -> None:
    conn.execute(
        """
        INSERT INTO cortex_briefs (
            brief_id, task, generated_at, tenant_id, agent_edited_files
        ) VALUES (%s, %s, %s, %s, %s)
        """,
        (str(brief_id), "task", generated_at, tenant_id, edited_files or []),
    )
    conn.commit()


def test_enqueue_and_list_pending_roundtrip(conn):
    repo = ConstraintCandidateRepository(conn)
    candidate = _candidate()

    candidate_id = repo.enqueue(candidate)
    rows = repo.list(tenant_id="t1")

    assert len(rows) == 1
    row = rows[0]
    assert row.id == candidate_id
    assert row.status == "pending"
    assert row.claim == candidate.claim
    assert row.proposed_target == candidate.proposed_target
    assert row.reviewed_at is None


def test_enqueue_is_idempotent_per_brief_and_hypothesis(conn):
    repo = ConstraintCandidateRepository(conn)
    brief_id = str(uuid4())
    tenant_id = str(uuid4())
    first = repo.enqueue(_candidate(brief_id=brief_id, hypothesis_id="h1", tenant_id=tenant_id))
    second = repo.enqueue(_candidate(brief_id=brief_id, hypothesis_id="h1", tenant_id=tenant_id))

    assert first == second
    rows = repo.list(tenant_id=tenant_id)
    assert len(rows) == 1
    assert rows[0].source_brief_id == UUID(brief_id)


def test_review_marks_candidate_promoted(conn):
    repo = ConstraintCandidateRepository(conn)
    candidate_id = repo.enqueue(_candidate())
    promoted_constraint_id = ConstraintRepository(conn).add(
        scope_pattern="checkout",
        kind="known_issue",
        text="avoid bypassing lock",
        reason="race on checkout path",
        source_kind="test_fixture",
        source_ref="test:promotion-link",
        target={},
        tenant_id="t1",
    )

    updated = repo.review(
        candidate_id,
        resolution="promoted",
        promoted_constraint_id=promoted_constraint_id,
        tenant_id="t1",
    )

    assert updated is True
    row = repo.list(status="promoted", tenant_id="t1")[0]
    assert row.id == candidate_id
    assert row.status == "promoted"
    assert row.promoted_constraint_id == promoted_constraint_id
    assert row.reviewed_at is not None


def test_tenant_isolation_applies_to_list_and_review(conn):
    repo = ConstraintCandidateRepository(conn)
    candidate_id = repo.enqueue(_candidate())

    assert repo.list(tenant_id="other") == []
    assert repo.review(candidate_id, resolution="dismissed", tenant_id="other") is False
    assert repo.review(candidate_id, resolution="dismissed", tenant_id="t1") is True


def test_list_surfaces_linked_source_verifier_outcome(conn):
    tenant_id = str(uuid4())
    brief_id = uuid4()
    _insert_brief(
        conn,
        brief_id,
        tenant_id=tenant_id,
        edited_files=["src/auth.py"],
        generated_at=T0,
    )
    DecisionLogRepository(conn).record(
        brief_id=brief_id,
        feature_schema_version="v1",
        policy_version="p1",
        tenant_id=tenant_id,
    )
    Verifier(conn, now_fn=lambda: T0 + timedelta(days=30)).run_once(tenant_id=tenant_id)

    repo = ConstraintCandidateRepository(conn)
    repo.enqueue(_candidate(brief_id=str(brief_id), tenant_id=tenant_id))

    rows = repo.list(tenant_id=tenant_id)

    assert len(rows) == 1
    assert rows[0].source_brief_id == brief_id
    assert rows[0].source_verifier_outcome == {
        "status": "good",
        "reason": "stable_through_window",
        "window_days": 14,
    }


def test_list_can_filter_by_linked_verifier_status(conn):
    repo = ConstraintCandidateRepository(conn)
    good_tenant = str(uuid4())
    bad_tenant = str(uuid4())

    good_brief_id = uuid4()
    _insert_brief(
        conn,
        good_brief_id,
        tenant_id=good_tenant,
        edited_files=["src/good.py"],
        generated_at=T0,
    )
    DecisionLogRepository(conn).record(
        brief_id=good_brief_id,
        feature_schema_version="v1",
        policy_version="p1",
        tenant_id=good_tenant,
    )
    Verifier(conn, now_fn=lambda: T0 + timedelta(days=30)).run_once(tenant_id=good_tenant)
    repo.enqueue(_candidate(brief_id=str(good_brief_id), tenant_id=good_tenant, hypothesis_id="good"))

    bad_brief_id = uuid4()
    _insert_brief(
        conn,
        bad_brief_id,
        tenant_id=bad_tenant,
        edited_files=["src/bad.py"],
        generated_at=T0,
    )
    DecisionLogRepository(conn).record(
        brief_id=bad_brief_id,
        feature_schema_version="v1",
        policy_version="p1",
        tenant_id=bad_tenant,
    )
    conn.execute(
        """
        INSERT INTO cortex_git_commits (sha, author, committed_at, message, files_changed)
        VALUES (%s, %s, %s, %s, %s)
        """,
        ("sha-bad-filter", "test", T0 + timedelta(days=1), "hotfix bad", ["src/bad.py"]),
    )
    conn.execute(
        """
        INSERT INTO cortex_defect_corpus
            (sha, tenant_id, has_hotfix_keyword)
        VALUES (%s, %s, %s)
        """,
        ("sha-bad-filter", bad_tenant, True),
    )
    conn.commit()
    Verifier(conn, now_fn=lambda: T0 + timedelta(days=30)).run_once(tenant_id=bad_tenant)
    repo.enqueue(_candidate(brief_id=str(bad_brief_id), tenant_id=bad_tenant, hypothesis_id="bad"))

    bad_rows = repo.list(tenant_id=bad_tenant, verifier_status="bad")
    good_rows = repo.list(tenant_id=good_tenant, verifier_status="good")

    assert [row.source_hypothesis_id for row in bad_rows] == ["bad"]
    assert [row.source_hypothesis_id for row in good_rows] == ["good"]


def test_review_constraint_candidate_auto_promotes_to_active_constraint(conn):
    tenant_id = str(uuid4())
    repo = ConstraintCandidateRepository(conn)
    candidate_id = repo.enqueue(_candidate(tenant_id=tenant_id))

    result = review_constraint_candidate(
        conn,
        candidate_id=str(candidate_id),
        resolution="promoted",
        tenant_id=tenant_id,
    )

    assert result["status"] == "ok"
    assert result["reviewed"] is True
    assert result["created_constraint"] is True
    promoted_constraint_id = UUID(result["promoted_constraint_id"])

    row = repo.list(status="promoted", tenant_id=tenant_id)[0]
    assert row.status == "promoted"
    assert row.promoted_constraint_id == promoted_constraint_id

    constraints = ConstraintRepository(conn).for_scope("checkout", tenant_id=tenant_id)
    assert any(
        c.id == promoted_constraint_id
        and c.kind == "known_issue"
        and c.text == "avoid bypassing lock"
        and c.reason == "race on checkout path"
        and c.source_kind == "constraint_candidate"
        and c.source_ref == f"candidate:{candidate_id}"
        for c in constraints
    )


def test_review_constraint_candidate_blocks_promotion_when_verifier_is_good(conn):
    tenant_id = str(uuid4())
    brief_id = uuid4()
    _insert_brief(
        conn,
        brief_id,
        tenant_id=tenant_id,
        edited_files=["src/good.py"],
        generated_at=T0,
    )
    DecisionLogRepository(conn).record(
        brief_id=brief_id,
        feature_schema_version="v1",
        policy_version="p1",
        tenant_id=tenant_id,
    )
    Verifier(conn, now_fn=lambda: T0 + timedelta(days=30)).run_once(tenant_id=tenant_id)

    repo = ConstraintCandidateRepository(conn)
    candidate_id = repo.enqueue(_candidate(brief_id=str(brief_id), tenant_id=tenant_id))

    result = review_constraint_candidate(
        conn,
        candidate_id=str(candidate_id),
        resolution="promoted",
        tenant_id=tenant_id,
    )

    assert result == {
        "status": "blocked",
        "candidate_id": str(candidate_id),
        "reviewed": False,
        "resolution": "promoted",
        "promoted_constraint_id": None,
        "created_constraint": False,
        "promotion_readiness": "do_not_promote",
        "reason": "promotion_not_ready",
    }
    row = repo.list(status="pending", tenant_id=tenant_id)[0]
    assert row.status == "pending"
    assert row.promoted_constraint_id is None
    assert ConstraintRepository(conn).for_scope("checkout", tenant_id=tenant_id) == []


def test_review_constraint_candidate_promotes_when_verifier_is_bad(conn):
    tenant_id = str(uuid4())
    brief_id = uuid4()
    _insert_brief(
        conn,
        brief_id,
        tenant_id=tenant_id,
        edited_files=["src/bad.py"],
        generated_at=T0,
    )
    DecisionLogRepository(conn).record(
        brief_id=brief_id,
        feature_schema_version="v1",
        policy_version="p1",
        tenant_id=tenant_id,
    )
    conn.execute(
        """
        INSERT INTO cortex_git_commits (sha, author, committed_at, message, files_changed)
        VALUES (%s, %s, %s, %s, %s)
        """,
        ("sha-bad-promote", "test", T0 + timedelta(days=1), "hotfix bad", ["src/bad.py"]),
    )
    conn.execute(
        """
        INSERT INTO cortex_defect_corpus
            (sha, tenant_id, has_hotfix_keyword)
        VALUES (%s, %s, %s)
        """,
        ("sha-bad-promote", tenant_id, True),
    )
    conn.commit()
    Verifier(conn, now_fn=lambda: T0 + timedelta(days=30)).run_once(tenant_id=tenant_id)

    repo = ConstraintCandidateRepository(conn)
    candidate_id = repo.enqueue(_candidate(brief_id=str(brief_id), tenant_id=tenant_id))

    result = review_constraint_candidate(
        conn,
        candidate_id=str(candidate_id),
        resolution="promoted",
        tenant_id=tenant_id,
    )

    assert result["status"] == "ok"
    assert result["reviewed"] is True
    assert result["created_constraint"] is True
    assert result["promotion_readiness"] == "ready"
    promoted_constraint_id = UUID(result["promoted_constraint_id"])

    row = repo.list(status="promoted", tenant_id=tenant_id)[0]
    assert row.status == "promoted"
    assert row.promoted_constraint_id == promoted_constraint_id


def test_review_constraint_candidate_cannot_promote_already_reviewed_candidate(conn):
    tenant_id = str(uuid4())
    repo = ConstraintCandidateRepository(conn)
    candidate_id = repo.enqueue(_candidate(tenant_id=tenant_id))

    first = review_constraint_candidate(
        conn,
        candidate_id=str(candidate_id),
        resolution="dismissed",
        tenant_id=tenant_id,
    )
    second = review_constraint_candidate(
        conn,
        candidate_id=str(candidate_id),
        resolution="promoted",
        tenant_id=tenant_id,
    )

    assert first["status"] == "ok"
    assert second["status"] == "not_found"
    assert second["created_constraint"] is False
    row = repo.list(status="dismissed", tenant_id=tenant_id)[0]
    assert row.status == "dismissed"


def test_review_constraint_candidate_reports_reused_constraint_when_duplicate_candidate_promotes(conn):
    tenant_id = str(uuid4())
    repo = ConstraintCandidateRepository(conn)
    first_id = repo.enqueue(_candidate(hypothesis_id="h1", tenant_id=tenant_id))
    first = review_constraint_candidate(
        conn,
        candidate_id=str(first_id),
        resolution="promoted",
        tenant_id=tenant_id,
    )

    second_id = repo.enqueue(_candidate(hypothesis_id="h2", tenant_id=tenant_id))
    second = review_constraint_candidate(
        conn,
        candidate_id=str(second_id),
        resolution="promoted",
        tenant_id=tenant_id,
    )

    assert first["status"] == "ok"
    assert first["created_constraint"] is True
    assert second["status"] == "ok"
    assert second["created_constraint"] is False
    assert second["promoted_constraint_id"] == first["promoted_constraint_id"]
