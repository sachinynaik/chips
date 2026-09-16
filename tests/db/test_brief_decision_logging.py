"""Gate: every brief BriefBuilder.build produces emits exactly one decision row.

This is the bandit-design "log-count = brief-count audit" (step 3) — the test
that makes the cortex_decision_log a *live* foundation rather than a dead schema.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from chips.compiler.builder import BriefBuilder
from chips.compiler.decision_log_repository import DecisionLogRepository
from chips.ops.measure_shadow_gate import measure_shadow_gate_for_tenant
from chips.verifier.artifact_repository import VerificationArtifactRepository
from chips.verifier.brief_artifact_repository import BriefVerificationArtifactRepository
from chips.verifier.shadow_gate_review_repository import (
    ShadowGateReview,
    ShadowGateReviewRepository,
)
from chips.compiler.policy_version import FEATURE_SCHEMA_VERSION, active_policy_version

_TENANT = "aaaaaaaa-0000-0000-0000-000000000001"


def _make_embedder() -> MagicMock:
    embedder = MagicMock()
    embedder.embed.return_value = [0.1] * 768
    return embedder


def _make_compressor() -> MagicMock:
    compressor = MagicMock()
    compressor.compress.return_value = "compressed"
    compressor.compress_with_trace.return_value = ("compressed", [])
    return compressor


def _decision_rows(conn, brief_id) -> list[tuple]:
    return conn.execute(
        "SELECT id, feature_schema_version, propensity, policy_version, "
        "context_features, action, latency_ms, composite_reward, feedback, "
        "verifier_outcome, downstream_success "
        "FROM cortex_decision_log WHERE brief_id = %s",
        (str(brief_id),),
    ).fetchall()


def test_build_logs_exactly_one_decision_per_brief(conn):
    brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build_and_log(
        "fix the login crash", scope="auth", tenant_id=_TENANT
    )
    rows = _decision_rows(conn, brief.brief_id)
    assert len(rows) == 1


def test_two_builds_log_two_decisions(conn):
    builder = BriefBuilder(conn, _make_embedder(), _make_compressor())
    b1 = builder.build_and_log("task one", tenant_id=_TENANT)
    b2 = builder.build_and_log("task two", tenant_id=_TENANT)
    assert len(_decision_rows(conn, b1.brief_id)) == 1
    assert len(_decision_rows(conn, b2.brief_id)) == 1


def test_logged_decision_uses_content_hash_policy_version(conn):
    brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build_and_log(
        "fix crash", tenant_id=_TENANT
    )
    row = _decision_rows(conn, brief.brief_id)[0]
    assert row[3] == active_policy_version()
    assert str(row[3]).startswith("pv-")  # content hash, not free text


def test_logged_decision_is_deterministic_foundation_shape(conn):
    brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build_and_log(
        "fix crash", tenant_id=_TENANT
    )
    row = _decision_rows(conn, brief.brief_id)[0]
    assert row[1] == FEATURE_SCHEMA_VERSION
    assert row[2] == 1.0  # propensity (deterministic policy)
    assert row[4]  # context_features populated
    assert row[6] == brief.latency_ms
    # Reward columns stay NULL in Foundation (gated on Phase-3 verifier).
    assert row[7] is None  # composite_reward
    assert row[8] is None  # feedback
    assert row[9] is None  # verifier_outcome
    assert row[10] is None  # downstream_success


def test_decision_is_tenant_scoped_to_the_brief(conn):
    brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build_and_log(
        "fix crash", tenant_id=_TENANT
    )
    row = conn.execute(
        "SELECT tenant_id FROM cortex_decision_log WHERE brief_id = %s",
        (str(brief.brief_id),),
    ).fetchone()
    assert str(row[0]) == _TENANT


def test_shadow_verifier_outcome_is_first_write_wins(conn):
    brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build_and_log(
        "fix crash", tenant_id=_TENANT
    )
    decision_id = _decision_rows(conn, brief.brief_id)[0][0]
    repository = DecisionLogRepository(conn)
    first = {"status": "good", "reason": "matured_without_adverse_event"}
    conflicting_later_label = {"status": "bad", "reason": "must-not-overwrite"}

    assert repository.set_verifier_outcome(decision_id, first, tenant_id=_TENANT)
    assert not repository.set_verifier_outcome(
        decision_id, conflicting_later_label, tenant_id=_TENANT
    )
    assert conn.execute(
        "SELECT verifier_outcome FROM cortex_decision_log WHERE id = %s",
        (str(decision_id),),
    ).fetchone()[0] == first


def test_shadow_gate_review_requires_labeled_decision_and_persists_evidence(conn):
    brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build_and_log(
        "fix crash", tenant_id=_TENANT
    )
    decision_id = _decision_rows(conn, brief.brief_id)[0][0]
    review = ShadowGateReview(
        decision_id=decision_id,
        reviewer="operator-a",
        reference_outcome="bad",
        evidence_artifact_ids=("review:incident-42",),
    )
    repository = ShadowGateReviewRepository(conn)
    VerificationArtifactRepository(conn).capture(
        _TENANT, "review:incident-42", "review", {"incident": "42"}
    )
    BriefVerificationArtifactRepository(conn).link(
        brief_id=brief.brief_id,
        tenant_id=_TENANT,
        artifact_ids=("review:incident-42",),
    )

    with pytest.raises(ValueError, match="missing, unlabelled"):
        repository.record(review, tenant_id=_TENANT)

    DecisionLogRepository(conn).set_verifier_outcome(
        decision_id, {"status": "bad"}, tenant_id=_TENANT
    )
    VerificationArtifactRepository(conn).capture(
        _TENANT, "review:unrelated", "review", {"incident": "unrelated"}
    )
    with pytest.raises(ValueError, match="unresolved or unrelated"):
        repository.record(
            ShadowGateReview(
                decision_id=decision_id,
                reviewer="operator-unrelated",
                reference_outcome="bad",
                evidence_artifact_ids=("review:unrelated",),
            ),
            tenant_id=_TENANT,
        )
    review_id = repository.record(review, tenant_id=_TENANT)

    assert conn.execute(
        """
        SELECT decision_id, tenant_id, reviewer, reference_outcome, evidence_artifact_ids
        FROM cortex_shadow_gate_reviews WHERE id = %s
        """,
        (str(review_id),),
    ).fetchone() == (
        decision_id,
        _TENANT,
        "operator-a",
        "bad",
        ["review:incident-42"],
    )

    assert repository.record(review, tenant_id=_TENANT) == review_id
    assert conn.execute(
        "SELECT count(*) FROM cortex_shadow_gate_reviews WHERE decision_id = %s AND reviewer = %s",
        (decision_id, "operator-a"),
    ).fetchone() == (1,)

    conflicting_review = ShadowGateReview(
        decision_id=decision_id,
        reviewer="operator-a",
        reference_outcome="good",
        evidence_artifact_ids=("review:incident-42",),
    )
    with pytest.raises(ValueError, match="immutable"):
        repository.record(conflicting_review, tenant_id=_TENANT)


def test_shadow_gate_measurement_reads_persisted_human_adjudications(conn, psycopg_url: str):
    repository = DecisionLogRepository(conn)
    review_repository = ShadowGateReviewRepository(conn)
    for verifier_status, reference_status in (("bad", "good"), ("good", "bad")):
        brief = BriefBuilder(conn, _make_embedder(), _make_compressor()).build_and_log(
            f"measure {verifier_status} {reference_status}", tenant_id=_TENANT
        )
        decision_id = _decision_rows(conn, brief.brief_id)[0][0]
        assert repository.set_verifier_outcome(
            decision_id, {"status": verifier_status}, tenant_id=_TENANT
        )
        evidence_artifact_id = f"review:{verifier_status}:{reference_status}"
        VerificationArtifactRepository(conn).capture(
            _TENANT,
            evidence_artifact_id,
            "review",
            {"reference_outcome": reference_status},
        )
        BriefVerificationArtifactRepository(conn).link(
            brief_id=brief.brief_id,
            tenant_id=_TENANT,
            artifact_ids=(evidence_artifact_id,),
        )
        review_repository.record(
            ShadowGateReview(
                decision_id=decision_id,
                reviewer=f"operator-{reference_status}",
                reference_outcome=reference_status,
                evidence_artifact_ids=(evidence_artifact_id,),
            ),
            tenant_id=_TENANT,
        )

    metrics = measure_shadow_gate_for_tenant(psycopg_url, tenant_id=_TENANT)

    assert metrics.reviewed_decisions == 2
    assert metrics.false_positives == 1
    assert metrics.false_negatives == 1
    assert metrics.false_positive_rate == 1.0
    assert metrics.false_negative_rate == 1.0
