from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from psycopg import sql

from chips.compiler.learning import BriefLearningService


def _attested_accepted() -> dict:
    """An accepted result CHIPS itself attests (only such results may feed learning)."""
    from chips.compiler.verification import (
        ATTESTED_BY_KEY, ATTESTED_BY_VERIFIER, VerificationCheck, VerificationResult,
    )

    return VerificationResult.from_checks(
        [VerificationCheck(check_id="test:unit", kind="test", status="passed",
                           source_artifact_ids=("find:source",))],
        execution_metadata={ATTESTED_BY_KEY: ATTESTED_BY_VERIFIER},
    ).to_payload()


def test_recompute_accepted_outcome_reinforces_only_cited_memories():
    conn = MagicMock()
    rows = [
        (
            _attested_accepted(),
            json.dumps([{"id": "m1"}, {"id": "m2"}]),
            json.dumps(
                [
                    {"item_type": "memory", "item_id": "m1", "score": 0.3},
                    {"item_type": "memory", "item_id": "m2", "score": 0.8},
                ]
            ),
            json.dumps({"cited_evidence": ["mem:m2", "find:fragility123"]}),
        )
    ]

    with patch.object(
        BriefLearningService,
        "_fetch_learning_rows",
        return_value=rows,
    ), patch("chips.compiler.learning.observe_learning_recompute"):
        updated = BriefLearningService(conn).recompute(tenant_id="tenant-x")

    assert updated == 1
    delete_sql, delete_params = conn.execute.call_args_list[0][0]
    insert_sql, insert_params = conn.execute.call_args_list[1][0]
    assert "DELETE FROM cortex_memory_feedback_scores" in delete_sql
    assert delete_params == ("tenant-x",)
    assert "INSERT INTO cortex_memory_feedback_scores" in insert_sql
    assert insert_params[0] == "m2"
    assert insert_params[1] == "tenant-x"
    assert insert_params[2] == 0.04000000000000001
    assert insert_params[3:] == (1, 0, 0)
    conn.commit.assert_called_once()


def test_recompute_falls_back_to_all_retrieved_memories_without_hypothesis_payload():
    conn = MagicMock()
    rows = [
        (
            _attested_accepted(),
            json.dumps([{"id": "m1"}, {"id": "m2"}]),
            json.dumps(
                [
                    {"item_type": "memory", "item_id": "m1", "score": 0.3},
                    {"item_type": "memory", "item_id": "m2", "score": 0.8},
                ]
            ),
            None,
        )
    ]

    with patch.object(
        BriefLearningService,
        "_fetch_learning_rows",
        return_value=rows,
    ), patch("chips.compiler.learning.observe_learning_recompute"):
        updated = BriefLearningService(conn).recompute(tenant_id="tenant-x")

    assert updated == 2
    first_insert = conn.execute.call_args_list[1][0][1]
    second_insert = conn.execute.call_args_list[2][0][1]
    assert first_insert[0] == "m1"
    assert first_insert[2] == 0.015
    assert second_insert[0] == "m2"
    assert second_insert[2] == 0.04000000000000001


def test_recompute_does_not_learn_from_rejected_or_ignored_outcomes():
    """Only accepted verifier outcomes may adjust durable memory ranking."""
    conn = MagicMock()
    rows = [
        (
            "rejected",
            json.dumps([{"id": "rejected-memory"}]),
            json.dumps(
                [
                    {
                        "item_type": "memory",
                        "item_id": "rejected-memory",
                        "score": 1.0,
                    }
                ]
            ),
            None,
        ),
        (
            "ignored",
            json.dumps([{"id": "ignored-memory"}]),
            json.dumps(
                [
                    {
                        "item_type": "memory",
                        "item_id": "ignored-memory",
                        "score": 1.0,
                    }
                ]
            ),
            None,
        ),
    ]

    with patch.object(
        BriefLearningService,
        "_fetch_learning_rows",
        return_value=rows,
    ), patch("chips.compiler.learning.observe_learning_recompute"):
        updated = BriefLearningService(conn).recompute(tenant_id="tenant-x")

    assert updated == 0
    assert conn.execute.call_count == 1  # Reset only; no score writes.


def test_fetch_learning_rows_reads_only_ready_verifier_replay_events():
    """The learning projection never reads human feedback or mutable brief rows."""
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = []

    BriefLearningService(conn)._fetch_learning_rows(tenant_id="tenant-x")

    query, params = conn.execute.call_args[0]
    assert isinstance(query, sql.Composed)
    rendered_query = str(query)
    assert "FROM cortex_learning_replay_events e" in rendered_query
    assert "e.status = 'ready'" in rendered_query
    assert "e.tenant_id = %s" in rendered_query
    assert params == ("tenant-x",)


def test_recompute_uses_the_frozen_policy_snapshot_from_the_replay_event():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    conn = MagicMock()
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:unit",
                kind="test",
                status="passed",
                source_artifact_ids=("find:source",),
            )
        ],
        execution_metadata={"attested_by": "chips-verifier"},
    )
    rows = [
        (
            verification.to_payload(),
            [{"id": "m1"}],
            [{"item_type": "memory", "item_id": "m1", "score": 0.8}],
            None,
            {"version": "memory-feedback-v2", "outcome_weights": {"accepted": 0.25}},
        )
    ]

    with patch.object(
        BriefLearningService,
        "_fetch_learning_rows",
        return_value=rows,
    ), patch("chips.compiler.learning.observe_learning_recompute"):
        updated = BriefLearningService(conn).recompute(tenant_id="tenant-x")

    assert updated == 1
    assert conn.execute.call_args_list[1][0][1][2] == 0.2


def test_recompute_ignores_accepted_results_chips_did_not_attest():
    """Owner ruling 2026-11-30: agent-claimed verification must not feed learning."""
    from chips.compiler.verification import VerificationCheck, VerificationResult

    claimed = VerificationResult.from_checks(
        [VerificationCheck(check_id="test:unit", kind="test", status="passed",
                           source_artifact_ids=("find:source",))]
    ).to_payload()
    rows = [
        ("accepted", json.dumps([{"id": "m1"}]), json.dumps([]), None),
        (claimed, json.dumps([{"id": "m1"}]), json.dumps([]), None),
    ]
    conn = MagicMock()
    with patch.object(BriefLearningService, "_fetch_learning_rows", return_value=rows), patch(
        "chips.compiler.learning.observe_learning_recompute"
    ):
        updated = BriefLearningService(conn).recompute(tenant_id="tenant-x")

    assert updated == 0
    assert not any(
        "INSERT INTO cortex_memory_feedback_scores" in str(call[0][0])
        for call in conn.execute.call_args_list
    )


def test_recompute_ignores_attested_results_that_are_not_accepted():
    """CHIPS attestation alone is not enough: only an attested *accepted* result may teach."""
    from chips.compiler.verification import (
        ATTESTED_BY_KEY, ATTESTED_BY_VERIFIER, VerificationCheck, VerificationCheckStatus,
        VerificationResult,
    )

    def attested(status: VerificationCheckStatus) -> dict:
        return VerificationResult.from_checks(
            [VerificationCheck(check_id="test:unit", kind="test", status=status,
                               source_artifact_ids=("find:source",))],
            execution_metadata={ATTESTED_BY_KEY: ATTESTED_BY_VERIFIER},
        ).to_payload()

    memories = json.dumps([{"id": "m1"}])
    signals = json.dumps([{"item_type": "memory", "item_id": "m1", "score": 0.8}])
    rows = [
        (attested("failed"), memories, signals, None),
        (attested("unavailable"), memories, signals, None),
    ]
    conn = MagicMock()
    with patch.object(BriefLearningService, "_fetch_learning_rows", return_value=rows), patch(
        "chips.compiler.learning.observe_learning_recompute"
    ):
        updated = BriefLearningService(conn).recompute(tenant_id="tenant-x")

    assert updated == 0
    assert not any(
        "INSERT INTO cortex_memory_feedback_scores" in str(call[0][0])
        for call in conn.execute.call_args_list
    )


def test_client_supplied_attestation_is_stripped():
    from chips.compiler.verification import (
        ATTESTED_BY_KEY, ATTESTED_BY_VERIFIER, VerificationCheck, VerificationResult,
        without_attestation, is_chips_attested,
    )

    forged = VerificationResult.from_checks(
        [VerificationCheck(check_id="test:unit", kind="test", status="passed",
                           source_artifact_ids=("find:source",))],
        execution_metadata={ATTESTED_BY_KEY: ATTESTED_BY_VERIFIER, "runner": "x"},
    )
    assert is_chips_attested(forged)
    cleaned = without_attestation(forged)
    assert not is_chips_attested(cleaned)
    assert dict(cleaned.execution_metadata) == {"runner": "x"}
