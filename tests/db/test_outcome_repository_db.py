from __future__ import annotations

from datetime import datetime, timezone
import json
from uuid import uuid4

import pytest

from chips.memory.outcome_repository import BriefOutcomeRepository
from chips.mcp.tools.hypotheses import submit_hypotheses
from chips.compiler.decision_log_repository import DecisionLogRepository
from chips.compiler.verification import VerificationCheck, VerificationResult

pytestmark = pytest.mark.timeout(180)


def _insert_brief(
    conn,
    brief_id,
    *,
    tenant_id: str,
    scope: str | None = None,
    generated_at: datetime | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO cortex_briefs (
            brief_id, task, scope, generated_at, tenant_id, agent_edited_files
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (
            str(brief_id),
            "task",
            scope,
            generated_at or datetime.now(timezone.utc),
            tenant_id,
            [],
        ),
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


def test_accepted_verifier_outcome_persists_append_only_learning_replay_event(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id, tenant_id=tenant_id, scope="checkout")
    conn.execute(
        """
        UPDATE cortex_briefs
        SET retrieved_memories = %s::jsonb, ranked_signals = %s::jsonb
        WHERE brief_id = %s
        """,
        (
            json.dumps([{"id": "memory-a"}]),
            json.dumps(
                [{"item_type": "memory", "item_id": "memory-a", "score": 0.8}]
            ),
            str(brief_id),
        ),
    )
    decision_id = DecisionLogRepository(conn).record(
        brief_id=brief_id,
        feature_schema_version="v1",
        policy_version="pv:stable",
        tenant_id=tenant_id,
    )
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:learning-replay",
                kind="test",
                status="passed",
                source_artifact_ids=("find:source",),
            )
        ]
    )

    outcome_id = BriefOutcomeRepository(conn).record(
        brief_id,
        outcome="accepted",
        tenant_id=tenant_id,
        verification_result=verification,
        source_artifact_resolver=lambda artifact_id: {"artifact_id": artifact_id},
    )

    row = conn.execute(
        """
        SELECT outcome_id, decision_id, status, decision_policy_version,
               learning_policy, reward_inputs
        FROM cortex_learning_replay_events
        WHERE outcome_id = %s
        """,
        (outcome_id,),
    ).fetchone()
    assert row is not None
    assert str(row[0]) == str(outcome_id)
    assert str(row[1]) == str(decision_id)
    assert row[2] == "ready"
    assert row[3] == "pv:stable"
    assert row[4] == {"version": "memory-feedback-v1", "outcome_weights": {"accepted": 0.05}}
    assert row[5] == verification.to_payload()

    with pytest.raises(Exception, match="append-only"):
        conn.execute(
            "UPDATE cortex_learning_replay_events SET status = 'unavailable' "
            "WHERE outcome_id = %s",
            (outcome_id,),
        )


def test_record_with_ack_persists_outcome_authority_fields(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    accepted_hypothesis_id = "strong"
    resolved_constraint_ids = [
        _insert_active_constraint(conn, tenant_id=tenant_id),
        _insert_active_constraint(conn, tenant_id=tenant_id),
    ]
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    _persist_hypothesis(conn, brief_id=brief_id, tenant_id=tenant_id, hypothesis_id=accepted_hypothesis_id)

    result = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome="accepted",
        tenant_id=tenant_id,
        accepted_hypothesis_id=accepted_hypothesis_id,
        resolved_constraint_ids=resolved_constraint_ids,
    )

    assert result.accepted_hypothesis_id == accepted_hypothesis_id
    assert result.resolved_constraint_ids == tuple(resolved_constraint_ids)
    stored = BriefOutcomeRepository(conn).get_for_brief(brief_id, tenant_id=tenant_id)
    assert stored[0]["accepted_hypothesis_id"] == accepted_hypothesis_id
    assert stored[0]["resolved_constraint_ids"] == [
        str(value) for value in resolved_constraint_ids
    ]


def test_verified_outcome_atomically_persists_append_only_lifecycle(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="focused-test",
                kind="test",
                status="passed",
                source_artifact_ids=("find:source",),
            )
        ]
    )

    recorded = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome="accepted",
        tenant_id=tenant_id,
        verification_result=verification,
        source_artifact_resolver=lambda _: {"kind": "lossless"},
    )

    rows = conn.execute(
        """
        SELECT event_index, state, source_artifact_ids, outcome_id
        FROM cortex_verification_lifecycle_events
        WHERE brief_id = %s
        ORDER BY event_index ASC
        """,
        (brief_id,),
    ).fetchall()
    assert [row[0:2] for row in rows] == [
        (1, "submitted"),
        (2, "verifying"),
        (3, "accepted"),
    ]
    assert rows[2][2] == ["find:source"]
    assert str(rows[2][3]) == str(recorded.outcome_id)


def test_direct_verified_outcome_record_cannot_bypass_lifecycle(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="focused-test",
                kind="test",
                status="passed",
                source_artifact_ids=("find:source",),
            )
        ]
    )

    outcome_id = BriefOutcomeRepository(conn).record(
        brief_id,
        outcome="accepted",
        tenant_id=tenant_id,
        verification_result=verification,
        source_artifact_resolver=lambda _: {"kind": "lossless"},
    )

    rows = conn.execute(
        """
        SELECT event_index, state, outcome_id
        FROM cortex_verification_lifecycle_events
        WHERE brief_id = %s
        ORDER BY event_index ASC
        """,
        (brief_id,),
    ).fetchall()
    assert [row[0:2] for row in rows] == [
        (1, "submitted"),
        (2, "verifying"),
        (3, "accepted"),
    ]
    assert str(rows[2][2]) == str(outcome_id)


def test_idempotent_verified_replay_rebuilds_missing_lifecycle_from_stored_payload(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="focused-test",
                kind="test",
                status="passed",
                source_artifact_ids=("find:source",),
            )
        ],
        execution_metadata={"runner": "ci"},
    )
    existing_outcome = conn.execute(
        """
        INSERT INTO cortex_brief_outcomes (
            brief_id, tenant_id, outcome, verification_payload, idempotency_key
        ) VALUES (%s, %s, %s, %s::jsonb, %s)
        RETURNING id
        """,
        (
            str(brief_id),
            tenant_id,
            "accepted",
            json.dumps(verification.to_payload()),
            "legacy-verified-retry",
        ),
    ).fetchone()
    assert existing_outcome is not None
    conn.commit()

    outcome_id = BriefOutcomeRepository(conn).record(
        brief_id,
        outcome="accepted",
        tenant_id=tenant_id,
        idempotency_key="legacy-verified-retry",
        verification_result=verification,
        source_artifact_resolver=lambda _: {"kind": "lossless"},
    )

    assert str(outcome_id) == str(existing_outcome[0])
    rows = conn.execute(
        """
        SELECT event_index, state, verification_payload, outcome_id
        FROM cortex_verification_lifecycle_events
        WHERE brief_id = %s
        ORDER BY event_index ASC
        """,
        (brief_id,),
    ).fetchall()
    assert [row[0:2] for row in rows] == [
        (1, "submitted"),
        (2, "verifying"),
        (3, "accepted"),
    ]
    assert rows[2][2] == verification.to_payload()
    assert str(rows[2][3]) == str(existing_outcome[0])


def test_record_with_ack_idempotent_replay_preserves_outcome_authority_fields(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    accepted_hypothesis_id = "strong"
    resolved_constraint_ids = [_insert_active_constraint(conn, tenant_id=tenant_id)]
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    _persist_hypothesis(conn, brief_id=brief_id, tenant_id=tenant_id, hypothesis_id=accepted_hypothesis_id)

    first = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome="accepted",
        tenant_id=tenant_id,
        idempotency_key="retry-accepted-hypothesis",
        accepted_hypothesis_id=accepted_hypothesis_id,
        resolved_constraint_ids=resolved_constraint_ids,
    )
    with pytest.raises(ValueError, match="idempotent outcome conflicts"):
        BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="accepted",
            tenant_id=tenant_id,
            idempotency_key="retry-accepted-hypothesis",
            accepted_hypothesis_id="other",
            resolved_constraint_ids=[uuid4()],
        )

    assert first.accepted_hypothesis_id == accepted_hypothesis_id
    assert first.resolved_constraint_ids == tuple(resolved_constraint_ids)


def test_record_with_ack_accepted_outcome_enqueues_retire_suggestions(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    accepted_hypothesis_id = "strong"
    resolved_constraint_ids = [_insert_active_constraint(conn, tenant_id=tenant_id)]
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    _persist_hypothesis(conn, brief_id=brief_id, tenant_id=tenant_id, hypothesis_id=accepted_hypothesis_id)

    result = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome="accepted",
        tenant_id=tenant_id,
        accepted_hypothesis_id=accepted_hypothesis_id,
        resolved_constraint_ids=resolved_constraint_ids,
    )

    assert result.retire_suggestion_ids


@pytest.mark.parametrize("outcome", ["rejected", "ignored"])
def test_record_with_ack_non_accepted_outcomes_do_not_enqueue_retire_suggestions(
    conn, outcome
):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    resolved_constraint_ids = [_insert_active_constraint(conn, tenant_id=tenant_id)]
    _insert_brief(conn, brief_id, tenant_id=tenant_id)

    first = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome=outcome,
        tenant_id=tenant_id,
        idempotency_key=f"retry-{outcome}",
        resolved_constraint_ids=resolved_constraint_ids,
    )
    second = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome=outcome,
        tenant_id=tenant_id,
        idempotency_key=f"retry-{outcome}",
        resolved_constraint_ids=resolved_constraint_ids,
    )

    assert first.retire_suggestion_ids == ()
    assert second.deduplicated is True
    assert second.retire_suggestion_ids == ()


def test_record_with_ack_rejects_unknown_accepted_hypothesis_id(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id, tenant_id=tenant_id)

    with pytest.raises(ValueError, match="accepted hypothesis not found"):
        BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="accepted",
            tenant_id=tenant_id,
            accepted_hypothesis_id="strong",
        )


def test_record_with_ack_accepts_hypothesis_id_persisted_from_submit_hypotheses(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    _persist_hypothesis(conn, brief_id=brief_id, tenant_id=tenant_id, hypothesis_id="strong")

    result = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome="accepted",
        tenant_id=tenant_id,
        accepted_hypothesis_id="strong",
    )

    assert result.accepted_hypothesis_id == "strong"


def test_record_with_ack_rejects_resolved_constraints_without_accepted_hypothesis(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    resolved_constraint_ids = [_insert_active_constraint(conn, tenant_id=tenant_id)]
    _insert_brief(conn, brief_id, tenant_id=tenant_id)

    with pytest.raises(ValueError, match="accepted_hypothesis_id is required"):
        BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="accepted",
            tenant_id=tenant_id,
            resolved_constraint_ids=resolved_constraint_ids,
        )


def test_record_rejects_resolved_constraints_without_accepted_hypothesis(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    resolved_constraint_ids = [_insert_active_constraint(conn, tenant_id=tenant_id)]
    _insert_brief(conn, brief_id, tenant_id=tenant_id)

    with pytest.raises(ValueError, match="accepted_hypothesis_id is required"):
        BriefOutcomeRepository(conn).record(
            brief_id,
            outcome="accepted",
            tenant_id=tenant_id,
            resolved_constraint_ids=resolved_constraint_ids,
        )


@pytest.mark.parametrize("method", ["record", "record_with_ack"])
def test_concurrent_outcomes_keep_both_writers_edited_files(conn, psycopg_url, method):
    # V7: the read-merge-write of agent_edited_files must not lose a concurrent
    # writer's files. Writer A holds its transaction open; writer B starts meanwhile.
    import threading

    import psycopg

    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    getattr(BriefOutcomeRepository(conn), method)(
        brief_id, outcome="ignored", tenant_id=tenant_id,
        edited_files=["src/a.py"], commit=False,
    )

    second = psycopg.connect(psycopg_url, autocommit=False)
    second.execute("SET lock_timeout = '30s'")
    second.commit()
    result: dict[str, object] = {}

    def writer_b() -> None:
        try:
            getattr(BriefOutcomeRepository(second), method)(
                brief_id, outcome="ignored", tenant_id=tenant_id, edited_files=["src/b.py"],
            )
            result["ok"] = True
        except Exception as error:  # surfaced by the assertion below
            result["error"] = error

    thread = threading.Thread(target=writer_b)
    try:
        thread.start()
        thread.join(1.5)  # B reaches its read of the brief row while A is still open
        conn.commit()
        thread.join(40)
        assert not thread.is_alive()
        assert "error" not in result, result.get("error")
        files = conn.execute(
            "SELECT agent_edited_files FROM cortex_briefs WHERE brief_id = %s",
            (str(brief_id),),
        ).fetchone()[0]
        assert sorted(files) == ["src/a.py", "src/b.py"]
    finally:
        thread.join(5)
        second.close()


def test_verified_rejection_enqueues_one_pending_candidate_atomically(conn):
    brief_id = uuid4()
    tenant_id = str(uuid4())
    hypothesis_id = "rejected-root-cause"
    _insert_brief(conn, brief_id, tenant_id=tenant_id)
    _persist_hypothesis(
        conn,
        brief_id=brief_id,
        tenant_id=tenant_id,
        hypothesis_id=hypothesis_id,
    )
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:reproduced-regression",
                kind="test",
                status="failed",
                source_artifact_ids=("mem:1",),
            )
        ]
    )

    repo = BriefOutcomeRepository(conn)
    first = repo.record_with_ack(
        brief_id,
        outcome="rejected",
        tenant_id=tenant_id,
        verification_result=verification,
        rejected_hypothesis_id=hypothesis_id,
        idempotency_key="verified-rejection-1",
        source_artifact_resolver=lambda _: {"kind": "lossless"},
    )
    second = repo.record_with_ack(
        brief_id,
        outcome="rejected",
        tenant_id=tenant_id,
        verification_result=verification,
        rejected_hypothesis_id=hypothesis_id,
        idempotency_key="verified-rejection-1",
        source_artifact_resolver=lambda _: {"kind": "lossless"},
    )

    candidate_rows = conn.execute(
        """
        SELECT status, source_brief_id, source_hypothesis_id, source_brief_outcome_id
        FROM cortex_constraint_candidates
        WHERE source_brief_id = %s AND source_hypothesis_id = %s
        """,
        (str(brief_id), hypothesis_id),
    ).fetchall()
    active_constraints = conn.execute(
        "SELECT count(*) FROM cortex_constraints WHERE tenant_id = %s",
        (tenant_id,),
    ).fetchone()[0]
    stored_outcome = repo.get_for_brief(brief_id, tenant_id=tenant_id)[0]

    assert first.outcome == "rejected"
    assert second.outcome_id == first.outcome_id
    assert second.deduplicated
    assert candidate_rows == [
        ("pending", brief_id, hypothesis_id, first.outcome_id)
    ]
    assert active_constraints == 0
    assert stored_outcome["rejected_hypothesis_id"] == hypothesis_id


def test_verified_regression_requires_review_before_it_reaches_future_briefs(conn):
    from unittest.mock import MagicMock, patch

    from chips.compiler.builder import BriefBuilder
    from chips.compiler.constraint_repository import ConstraintRepository
    from chips.compiler.constraints import assemble_hard_constraints
    from chips.compiler.models import SourceStatus
    from chips.mcp.tools.hypotheses import review_constraint_candidate
    from chips.verifier.artifact_repository import VerificationArtifactRepository

    brief_id = uuid4()
    tenant_id = str(uuid4())
    hypothesis_id = "checkout-lock-bypass"
    _insert_brief(conn, brief_id, tenant_id=tenant_id, scope="checkout")
    _persist_hypothesis(
        conn,
        brief_id=brief_id,
        tenant_id=tenant_id,
        hypothesis_id=hypothesis_id,
    )
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-lock-regression",
                kind="test",
                status="failed",
                source_artifact_ids=("mem:1",),
            )
        ]
    )
    artifacts = VerificationArtifactRepository(conn)
    assert artifacts.capture(
        tenant_id,
        "mem:1",
        "memory",
        {"artifact_id": "mem:1", "kind": "lossless-memory"},
    )

    outcome = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome="rejected",
        tenant_id=tenant_id,
        verification_result=verification,
        rejected_hypothesis_id=hypothesis_id,
        source_artifact_resolver=lambda artifact_id: artifacts.resolve(tenant_id, artifact_id),
    )
    assert outcome.candidate_id is not None
    assert ConstraintRepository(conn).for_scope("checkout", tenant_id=tenant_id) == []

    reviewed = review_constraint_candidate(
        conn,
        candidate_id=str(outcome.candidate_id),
        resolution="promoted",
        tenant_id=tenant_id,
    )
    assert reviewed["created_constraint"] is True

    learned = ConstraintRepository(conn).for_scope("checkout", tenant_id=tenant_id)
    hard_constraints = assemble_hard_constraints(
        learned,
        policy_forbidden=[],
        memory_invariants=[],
        hard_additions=[],
    )
    assert any("KNOWN ISSUE" in constraint and "root cause" in constraint for constraint in hard_constraints)
    assert learned[0].source_ref == f"candidate:{outcome.candidate_id}"

    embedder = MagicMock()
    embedder.embed.return_value = [0.1] * 768
    compressor = MagicMock()
    compressor.compress_with_trace.return_value = ("compressed", [])
    builder = BriefBuilder(conn, embedder, compressor)
    with (
        patch(
            "chips.compiler.builder.probe_runtime",
            return_value=SourceStatus(status="not_configured"),
        ),
        patch(
            "chips.compiler.builder.probe_workflow",
            return_value=SourceStatus(status="not_configured"),
        ),
    ):
        later_brief = builder.build(
            "fix checkout locking regression",
            scope="checkout",
            tenant_id=tenant_id,
        )
        unrelated_brief = builder.build(
            "fix payments retry",
            scope="payments",
            tenant_id=tenant_id,
        )

    assert any("KNOWN ISSUE" in item and "root cause" in item for item in later_brief.hard_constraints)
    assert not any("root cause" in item for item in unrelated_brief.hard_constraints)
    assert later_brief.evidence_bundle is not None
    assert later_brief.evidence_bundle.by_id(f"con:{learned[0].id}") is not None
    persisted = conn.execute(
        "SELECT hard_constraints FROM cortex_briefs WHERE brief_id = %s",
        (str(later_brief.brief_id),),
    ).fetchone()
    assert persisted is not None
    assert persisted[0] == later_brief.hard_constraints

    replacement_id, created = ConstraintRepository(conn).add_with_status(
        scope_pattern="checkout",
        kind="known_issue",
        text="Use the replacement checkout lock protocol",
        reason="operator-approved remediation",
        source_kind="operator",
        source_ref="operator:checkout-lock-review",
        target={"path": "src/checkout/lock.py"},
        tenant_id=tenant_id,
    )
    assert created is True
    ConstraintRepository(conn).supersede(
        superseded_constraint_id=learned[0].id,
        replacement_constraint_id=replacement_id,
        tenant_id=tenant_id,
        source_ref="operator:checkout-lock-review",
    )
    with (
        patch(
            "chips.compiler.builder.probe_runtime",
            return_value=SourceStatus(status="not_configured"),
        ),
        patch(
            "chips.compiler.builder.probe_workflow",
            return_value=SourceStatus(status="not_configured"),
        ),
    ):
        superseded_brief = builder.build(
            "fix checkout locking regression after remediation",
            scope="checkout",
            tenant_id=tenant_id,
        )

    assert any(
        "replacement checkout lock protocol" in item
        for item in superseded_brief.hard_constraints
    )
    assert not any("root cause" in item for item in superseded_brief.hard_constraints)
    audit = conn.execute(
        """
        SELECT superseded_constraint_id, replacement_constraint_id
        FROM cortex_constraint_supersessions
        WHERE superseded_constraint_id = %s
        """,
        (str(learned[0].id),),
    ).fetchone()
    assert audit == (learned[0].id, replacement_id)
