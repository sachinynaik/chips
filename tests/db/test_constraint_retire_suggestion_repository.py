from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from chips.compiler.constraint_retire_suggestion_repository import (
    ConstraintRetireSuggestionRepository,
)
from chips.compiler.decision_log_repository import DecisionLogRepository
from chips.memory.outcome_repository import BriefOutcomeRepository
from chips.mcp.tools.constraints import review_retire_suggestion
from chips.mcp.tools.hypotheses import submit_hypotheses
from chips.verifier.verifier import Verifier

pytestmark = pytest.mark.timeout(180)

T0 = datetime(2026, 8, 8, 12, 0, tzinfo=timezone.utc)


def _insert_brief(
    conn,
    brief_id,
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


def _insert_active_constraint(conn, *, tenant_id: str):
    constraint_id = uuid4()
    conn.execute(
        """
        INSERT INTO cortex_constraints (
            id, tenant_id, scope_pattern, kind, constraint_text, target, dedup_hash, status
        ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, 'active')
        """,
        (
            str(constraint_id),
            tenant_id,
            "*",
            "known_issue",
            f"constraint {constraint_id}",
            "{}",
            str(uuid4()),
        ),
    )
    conn.commit()
    return constraint_id


def _persist_hypothesis(conn, *, brief_id, tenant_id: str, hypothesis_id: str) -> None:
    submit_hypotheses(
        evidence_bundle={
            "bundle_id": str(brief_id),
            "constraints": [],
            "evidence": [
                {
                    "evidence_id": "mem:1",
                    "kind": "memory",
                    "label": "Memory 1",
                    "text": "retrieved memory",
                    "weight": 0.8,
                }
            ],
        },
        hypotheses=[
            {
                "hypothesis_id": hypothesis_id,
                "claim": "root cause",
                "mechanism": "bad state",
                "cited_evidence": ["mem:1"],
            }
        ],
        tenant_id=tenant_id,
        conn=conn,
    )


def _enqueue_retire_suggestion(
    conn,
    *,
    tenant_id: str,
    edited_files: list[str],
    make_bad: bool,
) -> tuple[UUID, UUID]:
    brief_id = uuid4()
    accepted_hypothesis_id = "strong"
    _insert_brief(
        conn,
        brief_id,
        tenant_id=tenant_id,
        edited_files=edited_files,
        generated_at=T0,
    )
    DecisionLogRepository(conn).record(
        brief_id=brief_id,
        feature_schema_version="v1",
        policy_version="p1",
        tenant_id=tenant_id,
    )
    if make_bad:
        conn.execute(
            """
            INSERT INTO cortex_git_commits (sha, author, committed_at, message, files_changed)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                "sha-retire-bad",
                "test",
                T0 + timedelta(days=1),
                "hotfix bad",
                edited_files,
            ),
        )
        conn.execute(
            """
            INSERT INTO cortex_defect_corpus
                (sha, tenant_id, has_hotfix_keyword)
            VALUES (%s, %s, %s)
            """,
            ("sha-retire-bad", tenant_id, True),
        )
        conn.commit()
    Verifier(conn, now_fn=lambda: T0 + timedelta(days=30)).run_once(tenant_id=tenant_id)

    constraint_id = _insert_active_constraint(conn, tenant_id=tenant_id)
    _persist_hypothesis(
        conn,
        brief_id=brief_id,
        tenant_id=tenant_id,
        hypothesis_id=accepted_hypothesis_id,
    )
    outcome = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome="accepted",
        tenant_id=tenant_id,
        accepted_hypothesis_id=accepted_hypothesis_id,
        resolved_constraint_ids=[constraint_id],
    )
    return outcome.retire_suggestion_ids[0], constraint_id


def test_review_retire_suggestion_retires_when_verifier_is_good(conn):
    tenant_id = str(uuid4())
    suggestion_id, constraint_id = _enqueue_retire_suggestion(
        conn,
        tenant_id=tenant_id,
        edited_files=["src/good.py"],
        make_bad=False,
    )

    result = review_retire_suggestion(
        conn,
        suggestion_id=str(suggestion_id),
        resolution="retired",
        tenant_id=tenant_id,
    )

    assert result == {
        "status": "ok",
        "suggestion_id": str(suggestion_id),
        "reviewed": True,
        "resolution": "retired",
        "retire_readiness": "ready",
    }
    row = ConstraintRetireSuggestionRepository(conn).list(
        status="retired",
        tenant_id=tenant_id,
    )[0]
    assert row.id == suggestion_id
    assert row.status == "retired"
    constraint_status = conn.execute(
        "SELECT status FROM cortex_constraints WHERE id = %s",
        (str(constraint_id),),
    ).fetchone()
    assert constraint_status == ("superseded",)


def test_review_retire_suggestion_blocks_retire_when_verifier_is_bad(conn):
    tenant_id = str(uuid4())
    suggestion_id, constraint_id = _enqueue_retire_suggestion(
        conn,
        tenant_id=tenant_id,
        edited_files=["src/bad.py"],
        make_bad=True,
    )

    result = review_retire_suggestion(
        conn,
        suggestion_id=str(suggestion_id),
        resolution="retired",
        tenant_id=tenant_id,
    )

    assert result == {
        "status": "blocked",
        "suggestion_id": str(suggestion_id),
        "reviewed": False,
        "resolution": "retired",
        "retire_readiness": "do_not_retire",
        "reason": "retire_not_ready",
    }
    row = ConstraintRetireSuggestionRepository(conn).list(
        status="pending",
        tenant_id=tenant_id,
    )[0]
    assert row.id == suggestion_id
    assert row.status == "pending"
    constraint_status = conn.execute(
        "SELECT status FROM cortex_constraints WHERE id = %s",
        (str(constraint_id),),
    ).fetchone()
    assert constraint_status == ("active",)
