"""Gap 1: BriefOutcomeRepository — unit tests with mock cursor."""
from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from psycopg import sql as psycopg_sql

from chips.compiler.verification import VerificationCheck, VerificationResult
from chips.memory.outcome_repository import BriefOutcomeRepository


def _resolve_artifact(artifact_id: str) -> dict[str, str]:
    return {"artifact_id": artifact_id}


def _make_repo():
    conn = MagicMock()
    fake_id = str(uuid.uuid4())
    # Brief existence check: brief found, stored tenant = None, edited_files = [].
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    # INSERT RETURNING id
    insert_mock = MagicMock()
    insert_mock.fetchone.return_value = (fake_id,)
    conn.execute.side_effect = [brief_mock, insert_mock]
    return BriefOutcomeRepository(conn), conn, fake_id


def test_record_with_ack_rejected_candidate_requires_a_scope_projection():
    brief_id = uuid.uuid4()
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    conn.execute.return_value = brief_mock
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout",
                kind="test",
                status="failed",
                source_artifact_ids=("test:checkout",),
            )
        ]
    )

    with pytest.raises(ValueError, match="brief scope is unavailable"):
        BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="rejected",
            verification_result=verification,
            rejected_hypothesis_id="root-cause",
            source_artifact_resolver=_resolve_artifact,
        )


@pytest.mark.parametrize("method_name", ["record", "record_with_ack"])
def test_idempotency_retry_rejects_changed_outcome_semantics(method_name):
    brief_id = uuid.uuid4()
    existing_outcome_id = uuid.uuid4()
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idempotency_mock = MagicMock()
    idempotency_mock.fetchone.return_value = (
        str(existing_outcome_id),
        None,
        "rejected",
        "original outcome",
        None,
        [],
        None,
        None,
    )
    conn.execute.side_effect = [brief_mock, idempotency_mock]

    with pytest.raises(ValueError, match="idempotent outcome conflicts"):
        getattr(BriefOutcomeRepository(conn), method_name)(
            brief_id,
            outcome="accepted",
            note="original outcome",
            idempotency_key="same-request-key",
        )


@pytest.mark.parametrize(
    "changed_field",
    [
        "submitted_note",
        "submitted_accepted_hypothesis_id",
        "submitted_resolved_constraint_ids",
        "submitted_rejected_hypothesis_id",
    ],
)
def test_idempotent_outcome_comparison_rejects_any_changed_authority(changed_field):
    request = {
        "submitted_outcome": "rejected",
        "submitted_note": "original outcome",
        "submitted_accepted_hypothesis_id": None,
        "submitted_resolved_constraint_ids": [uuid.UUID("00000000-0000-0000-0000-000000000001")],
        "submitted_rejected_hypothesis_id": "root-cause",
    }
    replacements = {
        "submitted_note": "changed outcome",
        "submitted_accepted_hypothesis_id": "different-accepted",
        "submitted_resolved_constraint_ids": [
            uuid.UUID("00000000-0000-0000-0000-000000000002")
        ],
        "submitted_rejected_hypothesis_id": "different-root-cause",
    }
    request[changed_field] = replacements[changed_field]

    with pytest.raises(ValueError, match="idempotent outcome conflicts"):
        BriefOutcomeRepository._assert_idempotent_outcome_matches(
            stored_outcome="rejected",
            stored_note="original outcome",
            stored_accepted_hypothesis_id=None,
            stored_resolved_constraint_ids=[
                uuid.UUID("00000000-0000-0000-0000-000000000001")
            ],
            stored_rejected_hypothesis_id="root-cause",
            **request,
        )


@pytest.mark.parametrize("method_name", ["record", "record_with_ack"])
@pytest.mark.parametrize(
    ("outcome", "verification_result"),
    [
        (
            "accepted",
            VerificationResult.from_checks(
                [
                    VerificationCheck(
                        check_id="test:passing",
                        kind="test",
                        status="passed",
                        source_artifact_ids=("diff:passing",),
                    )
                ]
            ),
        ),
        (
            "inconclusive",
            VerificationResult.from_checks(
                [
                    VerificationCheck(
                        check_id="test:unavailable",
                        kind="test",
                        status="unavailable",
                        source_artifact_ids=("diff:unavailable",),
                    )
                ]
            ),
        ),
        ("rejected", None),
    ],
)
def test_rejected_hypothesis_requires_deterministic_rejected_verification(
    method_name, outcome, verification_result
):
    brief_id = uuid.uuid4()
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    conn.execute.return_value = brief_mock

    with pytest.raises(
        ValueError,
        match="rejected_hypothesis_id is only valid for a deterministic rejected outcome",
    ):
        getattr(BriefOutcomeRepository(conn), method_name)(
            brief_id,
            outcome=outcome,
            verification_result=verification_result,
            rejected_hypothesis_id="unverified-root-cause",
            source_artifact_resolver=_resolve_artifact,
        )

    assert conn.execute.call_count == 1
    conn.commit.assert_not_called()


def test_record_returns_uuid():
    repo, _, fake_id = _make_repo()
    result = repo.record(uuid.uuid4(), outcome="accepted")
    assert isinstance(result, uuid.UUID)
    assert str(result) == fake_id


def test_record_commits_after_insert():
    repo, conn, _ = _make_repo()
    repo.record(uuid.uuid4(), outcome="rejected")
    conn.commit.assert_called_once()


def test_record_passes_outcome_to_sql():
    repo, conn, _ = _make_repo()
    brief_id = uuid.uuid4()
    repo.record(brief_id, outcome="ignored", note="too noisy")
    args = conn.execute.call_args[0]
    params = args[1]
    assert "ignored" in params
    assert "too noisy" in params


def test_record_persists_a_versioned_verification_payload():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    repo, conn, _ = _make_repo()
    source_mock = MagicMock()
    source_mock.fetchone.return_value = ([], [], None)
    conn.execute.side_effect = [*conn.execute.side_effect, source_mock]
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )

    with patch("chips.memory.outcome_repository.VerificationLifecycleRepository"), patch(
        "chips.memory.outcome_repository.LearningReplayRepository"
    ):
        repo.record(
            uuid.uuid4(),
            outcome="accepted",
            verification_result=result,
            source_artifact_resolver=_resolve_artifact,
        )

    insert_params = conn.execute.call_args_list[1].args[1]
    assert json.loads(insert_params[-2]) == result.to_payload()


def test_record_rejects_verifier_payload_without_lossless_artifact_resolver():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    repo, conn, _ = _make_repo()
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )

    with pytest.raises(ValueError, match="lossless artifact resolver"):
        repo.record(
            uuid.uuid4(),
            outcome="accepted",
            verification_result=result,
        )

    conn.execute.assert_not_called()


def test_record_captures_accepted_verifier_learning_replay_in_same_transaction():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    repo, conn, fake_id = _make_repo()
    source_mock = MagicMock()
    source_mock.fetchone.return_value = (
        [{"id": "memory-a"}],
        [{"item_id": "memory-a", "score": 0.8}],
        {"cited_evidence": ["mem:memory-a"]},
    )
    conn.execute.side_effect = [*conn.execute.side_effect, source_mock]
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )

    with patch("chips.memory.outcome_repository.VerificationLifecycleRepository"), patch(
        "chips.memory.outcome_repository.LearningReplayRepository"
    ) as replay_repository:
        repo.record(
            uuid.uuid4(),
            outcome="accepted",
            verification_result=result,
            source_artifact_resolver=_resolve_artifact,
        )

    replay_repository.return_value.capture.assert_called_once()
    kwargs = replay_repository.return_value.capture.call_args.kwargs
    assert str(kwargs["outcome_id"]) == fake_id
    assert kwargs["verification_result"] == result
    assert kwargs["retrieved_memories"] == [{"id": "memory-a"}]
    assert kwargs["commit"] is False


def test_record_with_ack_captures_accepted_verifier_learning_replay():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    outcome_id = str(uuid.uuid4())
    conn = MagicMock()
    brief_mock = MagicMock()
    stored_tenant_id = "tenant-a"
    brief_mock.fetchone.return_value = (stored_tenant_id, [])
    insert_mock = MagicMock()
    insert_mock.fetchone.return_value = (
        outcome_id,
        stored_tenant_id,
        "accepted",
        None,
        None,
        None,
        [],
    )
    source_mock = MagicMock()
    source_mock.fetchone.return_value = ([], [], None)
    conn.execute.side_effect = [brief_mock, insert_mock, source_mock]
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )

    with patch(
        "chips.memory.outcome_repository.VerificationLifecycleRepository"
    ) as lifecycle_cls, patch(
        "chips.memory.outcome_repository.LearningReplayRepository"
    ) as replay_repository:
        BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="accepted",
            verification_result=result,
            source_artifact_resolver=_resolve_artifact,
        )

    replay_repository.return_value.capture.assert_called_once()
    assert replay_repository.return_value.capture.call_args.kwargs["outcome_id"] == uuid.UUID(
        outcome_id
    )
    lifecycle = lifecycle_cls.return_value
    assert lifecycle.begin.call_args.kwargs["tenant_id"] == stored_tenant_id
    assert lifecycle.mark_verifying.call_args.kwargs["tenant_id"] == stored_tenant_id
    assert lifecycle.complete.call_args.kwargs["tenant_id"] == stored_tenant_id
    assert conn.execute.call_args_list[1].args[1][1] == stored_tenant_id


def test_record_uses_stored_tenant_for_verified_lifecycle_when_omitted():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    stored_tenant_id = "tenant-a"
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (stored_tenant_id, [])
    insert_mock = MagicMock()
    insert_mock.fetchone.return_value = (str(uuid.uuid4()),)
    source_mock = MagicMock()
    source_mock.fetchone.return_value = ([], [], None)
    conn.execute.side_effect = [brief_mock, insert_mock, source_mock]
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )

    with patch(
        "chips.memory.outcome_repository.VerificationLifecycleRepository"
    ) as lifecycle_cls, patch("chips.memory.outcome_repository.LearningReplayRepository"):
        BriefOutcomeRepository(conn).record(
            brief_id,
            outcome="accepted",
            verification_result=verification_result,
            source_artifact_resolver=_resolve_artifact,
        )

    lifecycle = lifecycle_cls.return_value
    assert lifecycle.begin.call_args.kwargs["tenant_id"] == stored_tenant_id
    assert lifecycle.mark_verifying.call_args.kwargs["tenant_id"] == stored_tenant_id
    assert lifecycle.complete.call_args.kwargs["tenant_id"] == stored_tenant_id
    assert conn.execute.call_args_list[1].args[1][1] == stored_tenant_id


@pytest.mark.parametrize(
    ("verification_result", "outcome"),
    [
        (
            VerificationResult.from_checks(
                [
                    VerificationCheck(
                        check_id="test:checkout-race",
                        kind="test",
                        status="unavailable",
                        source_artifact_ids=("test:checkout-race",),
                    )
                ]
            ),
            "inconclusive",
        ),
        (
            VerificationResult.from_checks([]),
            "verification_unavailable",
        ),
    ],
)
def test_record_with_ack_persists_nonterminal_verification_outcomes(
    verification_result,
    outcome: str,
) -> None:
    brief_id = uuid.uuid4()
    outcome_id = str(uuid.uuid4())
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    insert_mock = MagicMock()
    insert_mock.fetchone.return_value = (outcome_id, None, outcome, None, None, None, [])
    conn.execute.side_effect = [brief_mock, insert_mock]

    with patch("chips.memory.outcome_repository.VerificationLifecycleRepository") as lifecycle_cls:
        recorded = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome=outcome,
            verification_result=verification_result,
            source_artifact_resolver=_resolve_artifact,
        )

    assert recorded.outcome == outcome
    assert conn.execute.call_args_list[1].args[1][2] == outcome
    lifecycle = lifecycle_cls.return_value
    assert lifecycle.complete.call_args.kwargs["verification_result"] == verification_result


def test_record_rejects_an_outcome_that_conflicts_with_verification():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    repo, _, _ = _make_repo()
    result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )

    with pytest.raises(ValueError, match="verification result"):
        repo.record(
            uuid.uuid4(),
            outcome="rejected",
            verification_result=result,
            source_artifact_resolver=_resolve_artifact,
        )


def test_outcome_decoder_rejects_unknown_persisted_value() -> None:
    with pytest.raises(ValueError, match="unknown persisted outcome"):
        BriefOutcomeRepository._decode_outcome_value("unexpected")


def test_verified_rejection_candidate_uses_only_durable_hypothesis_fields() -> None:
    brief_id = uuid.uuid4()

    candidate = BriefOutcomeRepository._candidate_from_verified_rejection(
        brief_id=brief_id,
        tenant_id="tenant-x",
        scope="checkout",
        hypothesis_id="h1",
        payload={
            "claim": "checkout has a race",
            "mechanism": "inventory changes before payment commits",
            "cited_evidence": ["diff:abc123", "find:def456"],
            "touched_paths": ["src/checkout.py"],
            "touched_symbols": ["process_checkout"],
        },
    )

    assert candidate.source_brief_id == brief_id
    assert candidate.source_hypothesis_id == "h1"
    assert candidate.cited_evidence == ["diff:abc123", "find:def456"]
    assert candidate.proposed_target == {
        "path": "src/checkout.py",
        "symbol": "process_checkout",
    }


def test_verified_rejection_candidate_rejects_malformed_durable_payload() -> None:
    with pytest.raises(ValueError, match="claim"):
        BriefOutcomeRepository._candidate_from_verified_rejection(
            brief_id=uuid.uuid4(),
            tenant_id="tenant-x",
            scope="checkout",
            hypothesis_id="h1",
            payload={
                "mechanism": "missing claim",
                "cited_evidence": [],
            },
        )


def test_record_passes_tenant_id_when_provided():
    repo, conn, _ = _make_repo()
    tenant = "cccccccc-0000-0000-0000-000000000001"
    repo.record(uuid.uuid4(), outcome="accepted", tenant_id=tenant)
    args = conn.execute.call_args[0]
    params = args[1]
    assert tenant in params


def test_record_passes_none_tenant_when_omitted():
    repo, conn, _ = _make_repo()
    repo.record(uuid.uuid4(), outcome="accepted")
    args = conn.execute.call_args[0]
    params = args[1]
    assert None in params


def test_record_updates_brief_agent_edited_files_when_provided():
    conn = MagicMock()
    fake_id = str(uuid.uuid4())
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, ["src/existing.py"])
    update_brief_mock = MagicMock()
    insert_mock = MagicMock()
    insert_mock.fetchone.return_value = (fake_id,)
    conn.execute.side_effect = [brief_mock, update_brief_mock, insert_mock]

    repo = BriefOutcomeRepository(conn)
    repo.record(
        uuid.uuid4(),
        outcome="accepted",
        edited_files=["src/new.py", "src/existing.py"],
    )

    update_sql, update_params = conn.execute.call_args_list[1][0]
    assert "UPDATE cortex_briefs" in update_sql
    assert sorted(update_params[0]) == ["src/existing.py", "src/new.py"]


def test_record_leaves_the_transaction_open_when_commit_is_false():
    # V9: the caller owns the transaction when it passes commit=False.
    repo, conn, _ = _make_repo()

    repo.record(uuid.uuid4(), outcome="accepted", commit=False)

    conn.commit.assert_not_called()


def test_record_locks_the_brief_row_before_merging_edited_files():
    # V7: the brief read feeds a read-merge-write of agent_edited_files.
    repo, conn, _ = _make_repo()

    repo.record(uuid.uuid4(), outcome="accepted")

    brief_sql = conn.execute.call_args_list[0][0][0]
    assert "FROM cortex_briefs" in brief_sql and "FOR UPDATE" in brief_sql


def test_record_with_ack_locks_the_brief_row_before_merging_edited_files():
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = None
    conn.execute.return_value = brief_mock

    with pytest.raises(ValueError, match="brief_id not found"):
        BriefOutcomeRepository(conn).record_with_ack(uuid.uuid4(), outcome="accepted")

    brief_sql = conn.execute.call_args_list[0][0][0]
    assert "FROM cortex_briefs" in brief_sql and "FOR UPDATE" in brief_sql


def test_record_commits_by_default():
    repo, conn, _ = _make_repo()

    repo.record(uuid.uuid4(), outcome="accepted")

    conn.commit.assert_called_once()


def test_record_skips_brief_file_update_when_no_edited_files_provided():
    repo, conn, _ = _make_repo()

    repo.record(uuid.uuid4(), outcome="accepted")

    assert conn.execute.call_count == 2


def test_get_for_brief_returns_list():
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = []
    result = BriefOutcomeRepository(conn).get_for_brief(uuid.uuid4())
    assert isinstance(result, list)


def test_get_for_brief_returns_verification_payload_for_auditable_replay():
    conn = MagicMock()
    outcome_id = uuid.uuid4()
    brief_id = uuid.uuid4()
    payload = {
        "schema_version": 1,
        "outcome": "accepted",
        "checks": [],
    }
    conn.execute.return_value.fetchall.return_value = [
        (outcome_id, brief_id, None, "accepted", None, None, None, [], payload, None)
    ]

    outcomes = BriefOutcomeRepository(conn).get_for_brief(brief_id)

    assert outcomes[0]["verification_payload"] == payload


def test_get_for_brief_returns_rejected_hypothesis_id_for_auditable_replay():
    conn = MagicMock()
    outcome_id = uuid.uuid4()
    brief_id = uuid.uuid4()
    conn.execute.return_value.fetchall.return_value = [
        (
            outcome_id,
            brief_id,
            None,
            "rejected",
            None,
            None,
            None,
            [],
            {"schema_version": 1, "outcome": "rejected", "checks": []},
            "rejected-root-cause",
        )
    ]

    outcomes = BriefOutcomeRepository(conn).get_for_brief(brief_id)

    assert outcomes[0]["rejected_hypothesis_id"] == "rejected-root-cause"


def test_get_for_brief_uses_composed_sql_and_binds_tenant_filter():
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = []
    brief_id = uuid.uuid4()
    tenant = "cccccccc-0000-0000-0000-000000000001"
    BriefOutcomeRepository(conn).get_for_brief(brief_id, tenant_id=tenant)

    query, params = conn.execute.call_args.args
    assert isinstance(query, psycopg_sql.Composed)
    assert params == (str(brief_id), tenant)


def test_record_with_ack_updates_brief_agent_edited_files_on_idempotent_hit():
    brief_id = uuid.uuid4()
    existing_id = str(uuid.uuid4())
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, ["src/existing.py"])
    update_brief_mock = MagicMock()
    idem_mock = MagicMock()
    idem_mock.fetchone.return_value = (
        existing_id,
        None,
        "accepted",
        None,
        None,
        None,
        [],
        None,
    )
    conn.execute.side_effect = [brief_mock, idem_mock, update_brief_mock]

    result = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome="accepted",
        edited_files=["src/new.py"],
        idempotency_key="retry-1",
    )

    assert result.deduplicated is True
    update_sql, update_params = conn.execute.call_args_list[2][0]
    assert "UPDATE cortex_briefs" in update_sql
    assert sorted(update_params[0]) == ["src/existing.py", "src/new.py"]


def test_record_with_ack_persists_and_returns_outcome_authority_fields():
    brief_id = uuid.uuid4()
    outcome_id = str(uuid.uuid4())
    accepted_hypothesis_id = "strong"
    resolved_constraint_ids = [uuid.uuid4(), uuid.uuid4()]
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [], "checkout")
    hypothesis_mock = MagicMock()
    hypothesis_mock.fetchone.return_value = (1,)
    insert_mock = MagicMock()
    insert_mock.fetchone.return_value = (
        outcome_id,
        None,
        "accepted",
        "landed",
        None,
        accepted_hypothesis_id,
        resolved_constraint_ids,
    )
    conn.execute.side_effect = [brief_mock, hypothesis_mock, insert_mock]

    with patch(
        "chips.memory.outcome_repository.ConstraintRetireSuggestionRepository.enqueue_many",
        return_value=[uuid.uuid4(), uuid.uuid4()],
    ):
        result = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="accepted",
            note="landed",
            accepted_hypothesis_id=accepted_hypothesis_id,
            resolved_constraint_ids=resolved_constraint_ids,
        )

    insert_sql, insert_params = conn.execute.call_args_list[2][0]
    assert "accepted_hypothesis_id" in insert_sql
    assert "resolved_constraint_ids" in insert_sql
    assert insert_params[4] == accepted_hypothesis_id
    assert insert_params[5] == json.dumps(
        [str(value) for value in resolved_constraint_ids]
    )
    assert result.accepted_hypothesis_id == accepted_hypothesis_id
    assert result.resolved_constraint_ids == tuple(resolved_constraint_ids)


def test_record_with_ack_idempotent_hit_preserves_outcome_authority_fields():
    brief_id = uuid.uuid4()
    existing_id = str(uuid.uuid4())
    accepted_hypothesis_id = "strong"
    resolved_constraint_ids = [uuid.uuid4()]
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idem_mock = MagicMock()
    idem_mock.fetchone.return_value = (
        existing_id,
        None,
        "accepted",
        None,
        None,
        accepted_hypothesis_id,
        resolved_constraint_ids,
        None,
    )
    conn.execute.side_effect = [brief_mock, idem_mock]

    with patch(
        "chips.memory.outcome_repository.ConstraintRetireSuggestionRepository.enqueue_many",
        return_value=[uuid.uuid4()],
    ):
        result = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="accepted",
            accepted_hypothesis_id=accepted_hypothesis_id,
            resolved_constraint_ids=resolved_constraint_ids,
            idempotency_key="retry-2",
        )

    assert result.deduplicated is True
    assert result.accepted_hypothesis_id == accepted_hypothesis_id
    assert result.resolved_constraint_ids == tuple(resolved_constraint_ids)


def test_verified_idempotent_replay_reconciles_lifecycle_and_learning_snapshot():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    existing_id = uuid.uuid4()
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idem_mock = MagicMock()
    idem_mock.fetchone.return_value = (
        str(existing_id),
        None,
        "accepted",
        None,
        None,
        None,
        [],
        verification_result.to_payload(),
    )
    conn.execute.side_effect = [brief_mock, idem_mock]
    lifecycle = MagicMock()
    lifecycle.get_for_brief.return_value = ()
    lifecycle.begin.return_value = uuid.uuid4()

    with (
        patch(
            "chips.memory.outcome_repository.VerificationLifecycleRepository",
            return_value=lifecycle,
        ),
        patch.object(BriefOutcomeRepository, "_capture_learning_replay") as capture,
    ):
        result = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="accepted",
            idempotency_key="verified-retry",
            verification_result=verification_result,
            source_artifact_resolver=_resolve_artifact,
        )

    assert result.deduplicated is True
    lifecycle.begin.assert_called_once()
    lifecycle.mark_verifying.assert_called_once()
    lifecycle.complete.assert_called_once()
    capture.assert_called_once()
    conn.commit.assert_called_once()


def test_verified_idempotent_replay_backfills_missing_learning_snapshot():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    existing_id = uuid.uuid4()
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idem_mock = MagicMock()
    idem_mock.fetchone.return_value = (
        str(existing_id),
        None,
        "accepted",
        None,
        None,
        None,
        [],
        verification_result.to_payload(),
    )
    conn.execute.side_effect = [brief_mock, idem_mock]
    lifecycle = MagicMock()
    lifecycle.get_for_brief.return_value = ()
    lifecycle.begin.return_value = uuid.uuid4()

    with (
        patch(
            "chips.memory.outcome_repository.VerificationLifecycleRepository",
            return_value=lifecycle,
        ),
        patch.object(BriefOutcomeRepository, "_capture_learning_replay") as capture,
    ):
        result = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="accepted",
            idempotency_key="verified-retry",
            verification_result=verification_result,
            source_artifact_resolver=_resolve_artifact,
        )

    assert result.deduplicated is True
    capture.assert_called_once_with(
        outcome_id=existing_id,
        brief_id=brief_id,
        tenant_id=None,
        verification_result=verification_result,
        accepted_hypothesis_id=None,
    )


def test_record_idempotent_verified_replay_reconciles_lifecycle_and_learning_snapshot():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    existing_id = uuid.uuid4()
    stored_hypothesis_id = "stored-accepted-hypothesis"
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idempotency_mock = MagicMock()
    idempotency_mock.fetchone.return_value = (
        str(existing_id),
        None,
        "accepted",
        None,
        stored_hypothesis_id,
        [],
        verification_result.to_payload(),
        None,
    )
    conn.execute.side_effect = [brief_mock, idempotency_mock]
    lifecycle = MagicMock()
    lifecycle.get_for_brief.return_value = ()
    lifecycle.begin.return_value = uuid.uuid4()

    with (
        patch(
            "chips.memory.outcome_repository.VerificationLifecycleRepository",
            return_value=lifecycle,
        ),
        patch.object(BriefOutcomeRepository, "_capture_learning_replay") as capture,
    ):
        outcome_id = BriefOutcomeRepository(conn).record(
            brief_id,
            outcome="accepted",
            idempotency_key="verified-retry",
            verification_result=verification_result,
            accepted_hypothesis_id=stored_hypothesis_id,
            source_artifact_resolver=_resolve_artifact,
        )

    assert outcome_id == existing_id
    lifecycle.begin.assert_called_once()
    lifecycle.mark_verifying.assert_called_once()
    lifecycle.complete.assert_called_once()
    assert capture.call_args.kwargs["accepted_hypothesis_id"] == stored_hypothesis_id
    conn.commit.assert_called_once()


def test_idempotent_verified_replay_rejects_conflicting_stored_evidence():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    check = VerificationCheck(
        check_id="test:checkout-race",
        kind="test",
        status="passed",
        source_artifact_ids=("diff:abc123",),
    )
    stored_result = VerificationResult.from_checks(
        [check], execution_metadata={"runner": "stored"}
    )
    retry_result = VerificationResult.from_checks(
        [check], execution_metadata={"runner": "retry"}
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idempotency_mock = MagicMock()
    idempotency_mock.fetchone.return_value = (
        str(uuid.uuid4()),
        None,
        "accepted",
        None,
        None,
        [],
        stored_result.to_payload(),
        None,
    )
    conn.execute.side_effect = [brief_mock, idempotency_mock]

    with pytest.raises(
        ValueError, match="idempotent verification result conflicts with stored evidence"
    ):
        BriefOutcomeRepository(conn).record(
            brief_id,
            outcome="accepted",
                idempotency_key="verified-retry",
                verification_result=retry_result,
                source_artifact_resolver=_resolve_artifact,
            )

    conn.commit.assert_not_called()


def test_idempotent_verified_replay_rejects_legacy_row_without_lossless_payload():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idempotency_mock = MagicMock()
    idempotency_mock.fetchone.return_value = (
        str(uuid.uuid4()),
        None,
        "accepted",
        None,
        None,
        [],
        None,
        None,
    )
    conn.execute.side_effect = [brief_mock, idempotency_mock]

    with pytest.raises(
        ValueError, match="idempotent verified outcome lacks a lossless payload"
    ):
        BriefOutcomeRepository(conn).record(
            brief_id,
            outcome="accepted",
                idempotency_key="legacy-verified-retry",
                verification_result=verification_result,
                source_artifact_resolver=_resolve_artifact,
            )

    conn.commit.assert_not_called()


def test_idempotent_verified_replay_keeps_lifecycle_and_reconciles_learning_snapshot():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    existing_id = uuid.uuid4()
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idempotency_mock = MagicMock()
    idempotency_mock.fetchone.return_value = (
        str(existing_id),
        None,
        "accepted",
        None,
        None,
        [],
        verification_result.to_payload(),
        None,
    )
    conn.execute.side_effect = [brief_mock, idempotency_mock]
    lifecycle = MagicMock()
    lifecycle.get_for_brief.return_value = (
        SimpleNamespace(
            outcome_id=existing_id,
            verification_result=verification_result,
        ),
    )

    with (
        patch(
            "chips.memory.outcome_repository.VerificationLifecycleRepository",
            return_value=lifecycle,
        ),
        patch.object(BriefOutcomeRepository, "_capture_learning_replay") as capture,
    ):
        outcome_id = BriefOutcomeRepository(conn).record(
            brief_id,
            outcome="accepted",
            idempotency_key="verified-retry",
            verification_result=verification_result,
            source_artifact_resolver=_resolve_artifact,
        )

    assert outcome_id == existing_id
    lifecycle.begin.assert_not_called()
    lifecycle.mark_verifying.assert_not_called()
    lifecycle.complete.assert_not_called()
    capture.assert_called_once()
    conn.commit.assert_called_once()


def test_idempotent_verified_replay_uses_stored_brief_tenant_when_retry_omits_it():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    existing_id = uuid.uuid4()
    stored_tenant_id = "tenant-a"
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (stored_tenant_id, [])
    idempotency_mock = MagicMock()
    idempotency_mock.fetchone.return_value = (
        str(existing_id),
        stored_tenant_id,
        "accepted",
        None,
        None,
        [],
        verification_result.to_payload(),
        None,
    )
    conn.execute.side_effect = [brief_mock, idempotency_mock]
    lifecycle = MagicMock()
    lifecycle.get_for_brief.return_value = ()
    lifecycle.begin.return_value = uuid.uuid4()

    with (
        patch(
            "chips.memory.outcome_repository.VerificationLifecycleRepository",
            return_value=lifecycle,
        ),
        patch.object(BriefOutcomeRepository, "_capture_learning_replay") as capture,
    ):
        BriefOutcomeRepository(conn).record(
            brief_id,
            outcome="accepted",
            idempotency_key="verified-retry",
            verification_result=verification_result,
            source_artifact_resolver=_resolve_artifact,
        )

    lifecycle.get_for_brief.assert_called_once_with(
        brief_id=brief_id,
        tenant_id=stored_tenant_id,
    )
    assert lifecycle.begin.call_args.kwargs["tenant_id"] == stored_tenant_id
    assert capture.call_args.kwargs["tenant_id"] == stored_tenant_id


def test_acknowledged_idempotent_replay_uses_stored_brief_tenant_when_omitted():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    existing_id = uuid.uuid4()
    stored_tenant_id = "tenant-a"
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="passed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (stored_tenant_id, [])
    idempotency_mock = MagicMock()
    idempotency_mock.fetchone.return_value = (
        str(existing_id),
        stored_tenant_id,
        "accepted",
        None,
        None,
        None,
        [],
        verification_result.to_payload(),
    )
    conn.execute.side_effect = [brief_mock, idempotency_mock]
    lifecycle = MagicMock()
    lifecycle.get_for_brief.return_value = ()
    lifecycle.begin.return_value = uuid.uuid4()

    with (
        patch(
            "chips.memory.outcome_repository.VerificationLifecycleRepository",
            return_value=lifecycle,
        ),
        patch.object(BriefOutcomeRepository, "_capture_learning_replay") as capture,
    ):
        result = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="accepted",
            idempotency_key="verified-retry",
            verification_result=verification_result,
            source_artifact_resolver=_resolve_artifact,
        )

    assert result.deduplicated is True
    lifecycle.get_for_brief.assert_called_once_with(
        brief_id=brief_id,
        tenant_id=stored_tenant_id,
    )
    assert lifecycle.begin.call_args.kwargs["tenant_id"] == stored_tenant_id
    assert capture.call_args.kwargs["tenant_id"] == stored_tenant_id


def test_verified_rejection_candidate_links_the_persisted_outcome_id():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    outcome_id = uuid.uuid4()
    candidate_id = uuid.uuid4()
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="failed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [], "checkout")
    insert_mock = MagicMock()
    insert_mock.fetchone.return_value = (
        str(outcome_id),
        None,
        "rejected",
        None,
        None,
        None,
        [],
    )
    conn.execute.side_effect = [brief_mock, insert_mock]
    hypotheses = MagicMock()
    hypotheses.get.return_value = {
        "claim": "checkout race",
        "mechanism": "lock bypass",
        "cited_evidence": ["mem:1"],
        "touched_paths": ["src/checkout.py"],
        "touched_symbols": [],
    }
    lifecycle = MagicMock()
    lifecycle.begin.return_value = uuid.uuid4()
    candidates = MagicMock()
    candidates.enqueue.return_value = candidate_id

    with (
        patch(
            "chips.memory.outcome_repository.BriefHypothesisRepository",
            return_value=hypotheses,
        ),
        patch(
            "chips.memory.outcome_repository.VerificationLifecycleRepository",
            return_value=lifecycle,
        ),
        patch(
            "chips.memory.outcome_repository.ConstraintCandidateRepository",
            return_value=candidates,
        ),
    ):
        recorded = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
                outcome="rejected",
                verification_result=verification_result,
                rejected_hypothesis_id="checkout-race",
                source_artifact_resolver=_resolve_artifact,
            )

    candidate = candidates.enqueue.call_args.args[0]
    assert candidate.source_brief_outcome_id == outcome_id
    assert recorded.candidate_id == candidate_id


def test_verified_rejection_idempotent_retry_returns_durable_provenance_only():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    outcome_id = uuid.uuid4()
    stored_candidate_id = uuid.uuid4()
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="failed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idempotency_mock = MagicMock()
    idempotency_mock.fetchone.return_value = (
        str(outcome_id),
        None,
        "rejected",
        "stored rejection",
        None,
        None,
        [],
        verification_result.to_payload(),
        "stored-hypothesis",
        stored_candidate_id,
    )
    conn.execute.side_effect = [brief_mock, idempotency_mock]
    lifecycle = MagicMock()
    lifecycle.get_for_brief.return_value = ()
    lifecycle.begin.return_value = uuid.uuid4()
    candidates = MagicMock()

    with (
        patch(
            "chips.memory.outcome_repository.VerificationLifecycleRepository",
            return_value=lifecycle,
        ),
        patch(
            "chips.memory.outcome_repository.ConstraintCandidateRepository",
            return_value=candidates,
        ),
    ):
        recorded = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="rejected",
            note="stored rejection",
            idempotency_key="rejection-retry",
            verification_result=verification_result,
            rejected_hypothesis_id="stored-hypothesis",
            source_artifact_resolver=_resolve_artifact,
        )

    assert recorded.deduplicated is True
    assert recorded.rejected_hypothesis_id == "stored-hypothesis"
    assert recorded.candidate_id == stored_candidate_id
    candidates.enqueue.assert_not_called()


def test_verified_rejection_retry_keeps_link_after_candidate_review():
    from chips.compiler.verification import VerificationCheck, VerificationResult

    brief_id = uuid.uuid4()
    outcome_id = uuid.uuid4()
    reviewed_candidate_id = uuid.uuid4()
    verification_result = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="test:checkout-race",
                kind="test",
                status="failed",
                source_artifact_ids=("diff:abc123",),
            )
        ]
    )
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idempotency_mock = MagicMock()
    idempotency_mock.fetchone.return_value = (
        str(outcome_id),
        None,
        "rejected",
        "stored rejection",
        None,
        None,
        [],
        verification_result.to_payload(),
        "stored-hypothesis",
        reviewed_candidate_id,
    )
    conn.execute.side_effect = [brief_mock, idempotency_mock]
    lifecycle = MagicMock()
    lifecycle.get_for_brief.return_value = ()
    lifecycle.begin.return_value = uuid.uuid4()

    with patch(
        "chips.memory.outcome_repository.VerificationLifecycleRepository",
        return_value=lifecycle,
    ):
        recorded = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="rejected",
            note="stored rejection",
            idempotency_key="reviewed-rejection-retry",
            verification_result=verification_result,
            rejected_hypothesis_id="stored-hypothesis",
            source_artifact_resolver=_resolve_artifact,
        )

    idempotency_sql = conn.execute.call_args_list[1].args[0]
    assert "candidate.status = 'pending'" not in idempotency_sql
    assert recorded.candidate_id == reviewed_candidate_id


def test_record_with_ack_rejected_outcome_skips_retire_enqueue():
    brief_id = uuid.uuid4()
    outcome_id = str(uuid.uuid4())
    resolved_constraint_ids = [uuid.uuid4()]
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    insert_mock = MagicMock()
    insert_mock.fetchone.return_value = (
        outcome_id,
        None,
        "rejected",
        "nope",
        None,
        None,
        resolved_constraint_ids,
    )
    conn.execute.side_effect = [brief_mock, insert_mock]

    with patch(
        "chips.memory.outcome_repository.ConstraintRetireSuggestionRepository.enqueue_many",
        return_value=[uuid.uuid4()],
    ) as enqueue_many:
        result = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="rejected",
            note="nope",
            resolved_constraint_ids=resolved_constraint_ids,
        )

    enqueue_many.assert_not_called()
    assert result.retire_suggestion_ids == ()


def test_record_with_ack_ignored_idempotent_hit_skips_retire_enqueue():
    brief_id = uuid.uuid4()
    existing_id = str(uuid.uuid4())
    resolved_constraint_ids = [uuid.uuid4()]
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    idem_mock = MagicMock()
    idem_mock.fetchone.return_value = (
        existing_id,
        None,
        "ignored",
        None,
        None,
        None,
        resolved_constraint_ids,
        None,
    )
    conn.execute.side_effect = [brief_mock, idem_mock]

    with patch(
        "chips.memory.outcome_repository.ConstraintRetireSuggestionRepository.enqueue_many",
        return_value=[uuid.uuid4()],
    ) as enqueue_many:
        result = BriefOutcomeRepository(conn).record_with_ack(
            brief_id,
            outcome="ignored",
            resolved_constraint_ids=resolved_constraint_ids,
            idempotency_key="retry-ignored",
        )

    enqueue_many.assert_not_called()
    assert result.deduplicated is True
    assert result.retire_suggestion_ids == ()


def test_record_with_ack_rejects_resolved_constraints_without_accepted_hypothesis():
    brief_id = uuid.uuid4()
    resolved_constraint_ids = [uuid.uuid4()]
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    conn.execute.side_effect = [brief_mock]

    with patch(
        "chips.memory.outcome_repository.ConstraintRetireSuggestionRepository.enqueue_many",
        return_value=[uuid.uuid4()],
    ) as enqueue_many:
        try:
            BriefOutcomeRepository(conn).record_with_ack(
                brief_id,
                outcome="accepted",
                resolved_constraint_ids=resolved_constraint_ids,
            )
            assert False, "expected ValueError"
        except ValueError as exc:
            assert "accepted_hypothesis_id is required" in str(exc)

    enqueue_many.assert_not_called()


def test_record_rejects_resolved_constraints_without_accepted_hypothesis():
    brief_id = uuid.uuid4()
    resolved_constraint_ids = [uuid.uuid4()]
    conn = MagicMock()
    brief_mock = MagicMock()
    brief_mock.fetchone.return_value = (None, [])
    conn.execute.side_effect = [brief_mock]

    try:
        BriefOutcomeRepository(conn).record(
            brief_id,
            outcome="accepted",
            resolved_constraint_ids=resolved_constraint_ids,
        )
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "accepted_hypothesis_id is required" in str(exc)
