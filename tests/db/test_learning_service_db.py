from __future__ import annotations

import json
from unittest.mock import patch
from uuid import UUID, uuid4

from chips.compiler.decision_log_repository import DecisionLogRepository
from chips.compiler.learning import BriefLearningService
from chips.compiler.learning_policy import DEFAULT_LEARNING_POLICY
from chips.compiler.verification import VerificationCheck, VerificationResult


def test_recompute_reads_payload_for_accepted_hypothesis_only(conn) -> None:
    brief_id = str(uuid4())
    tenant_id = str(uuid4())
    memory_1 = str(uuid4())
    memory_2 = str(uuid4())
    conn.execute(
        """
        INSERT INTO cortex_briefs (
            brief_id, task, tenant_id, retrieved_memories, ranked_signals
        ) VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
        """,
        (
            brief_id,
            "Validate accepted hypothesis payload join",
            tenant_id,
            json.dumps([{"id": memory_1}, {"id": memory_2}]),
            json.dumps(
                [
                    {"item_type": "memory", "item_id": memory_1, "score": 0.3},
                    {"item_type": "memory", "item_id": memory_2, "score": 0.8},
                ]
            ),
        ),
    )
    conn.execute(
        """
        INSERT INTO cortex_brief_outcomes (
            brief_id, tenant_id, outcome, accepted_hypothesis_id
        ) VALUES (%s, %s, %s, %s)
        """,
        (brief_id, tenant_id, "accepted", "h-accepted"),
    )
    conn.execute(
        """
        INSERT INTO cortex_brief_hypotheses (
            brief_id, tenant_id, hypothesis_id, payload
        ) VALUES (%s, %s, %s, %s::jsonb)
        """,
        (
            brief_id,
            tenant_id,
            "h-accepted",
            json.dumps({"cited_evidence": [f"mem:{memory_2}", "find:fragility123"]}),
        ),
    )
    conn.execute(
        """
        INSERT INTO cortex_brief_hypotheses (
            brief_id, tenant_id, hypothesis_id, payload
        ) VALUES (%s, %s, %s, %s::jsonb)
        """,
        (
            brief_id,
            tenant_id,
            "h-other",
            json.dumps({"cited_evidence": [f"mem:{memory_1}"]}),
        ),
    )

    # Learning consumes immutable replay events, not mutable outcome rows. Keep the
    # test focused on the accepted-hypothesis projection it is meant to exercise.
    policy = DEFAULT_LEARNING_POLICY.snapshot()
    policy_version = policy["version"]
    assert isinstance(policy_version, str)
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:accepted-hypothesis",
                kind="test",
                status="passed",
                source_artifact_ids=(f"mem:{memory_2}",),
            )
        ],
        # Only CHIPS-attested results may feed learning (owner ruling 2026-11-30).
        execution_metadata={"attested_by": "chips-verifier"},
    )
    decision_id = DecisionLogRepository(conn).record(
        brief_id=UUID(brief_id),
        feature_schema_version="test-v1",
        policy_version=policy_version,
        tenant_id=tenant_id,
    )
    conn.execute(
        """
        INSERT INTO cortex_learning_replay_events (
            event_id, outcome_id, brief_id, tenant_id, decision_id, status,
            decision_policy_version, learning_policy,
            reward_inputs, retrieved_memories, ranked_signals, hypothesis_payload
        )
        SELECT
            %s, id, %s, %s, %s, 'ready', %s, %s::jsonb, %s::jsonb,
            %s::jsonb, %s::jsonb, %s::jsonb
        FROM cortex_brief_outcomes
        WHERE brief_id = %s
        """,
        (
            str(uuid4()),
            brief_id,
            tenant_id,
            decision_id,
            policy_version,
            json.dumps(policy),
                json.dumps(verification.to_payload()),
            json.dumps([{"id": memory_1}, {"id": memory_2}]),
            json.dumps(
                [
                    {"item_type": "memory", "item_id": memory_1, "score": 0.3},
                    {"item_type": "memory", "item_id": memory_2, "score": 0.8},
                ]
            ),
            json.dumps({"cited_evidence": [f"mem:{memory_2}", "find:fragility123"]}),
            brief_id,
        ),
    )

    with patch("chips.compiler.learning.observe_learning_recompute"):
        updated = BriefLearningService(conn).recompute(tenant_id=tenant_id)

    rows = conn.execute(
        """
            SELECT memory_id, tenant_id, confidence_adjustment,
                   accepted_count, rejected_count, ignored_count
            FROM cortex_memory_feedback_scores
            WHERE tenant_id = %s
            ORDER BY memory_id
            """,
            (tenant_id,),
        ).fetchall()

    assert updated == 1
    assert len(rows) == 1
    assert str(rows[0][0]) == memory_2
    assert rows[0][1:] == (tenant_id, 0.04000000000000001, 1, 0, 0)

    with patch("chips.compiler.learning.observe_learning_recompute"):
        replayed = BriefLearningService(conn).recompute(tenant_id=tenant_id)
    replayed_rows = conn.execute(
        """
            SELECT memory_id, tenant_id, confidence_adjustment,
                   accepted_count, rejected_count, ignored_count
            FROM cortex_memory_feedback_scores
            WHERE tenant_id = %s
            ORDER BY memory_id
            """,
        (tenant_id,),
    ).fetchall()

    assert replayed == updated
    assert replayed_rows == rows
