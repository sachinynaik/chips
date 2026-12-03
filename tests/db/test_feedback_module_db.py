from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import psycopg
import pytest

from chips.compiler.verification import VerificationCheck, VerificationResult
from chips.mcp.modules.feedback import FeedbackModule
from chips.mcp.tools.hypotheses import submit_hypotheses
from chips.verifier.artifact_repository import VerificationArtifactRepository


def _insert_brief(conn, *, brief_id, tenant_id: str) -> None:
    conn.execute(
        """
        INSERT INTO cortex_briefs (
            brief_id, task, scope, generated_at, tenant_id, agent_edited_files
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (
            str(brief_id),
            "runtime feedback proof",
            "runtime-feedback",
            datetime.now(timezone.utc),
            tenant_id,
            [],
        ),
    )
    conn.commit()


def _persist_rejected_hypothesis(conn, *, brief_id, tenant_id: str, hypothesis_id: str) -> None:
    submit_hypotheses(
        evidence_bundle={
            "bundle_id": str(brief_id),
            "constraints": [],
            "evidence": [
                {
                    "evidence_id": "mem:feedback-runtime",
                    "kind": "memory",
                    "label": "Runtime evidence",
                    "text": "deterministic persisted evidence",
                    "weight": 1.0,
                }
            ],
        },
        hypotheses=[
            {
                "hypothesis_id": hypothesis_id,
                "claim": "The verified change regresses deterministic behavior.",
                "mechanism": "A focused test reproduces the regression.",
                "cited_evidence": ["mem:feedback-runtime"],
            }
        ],
        tenant_id=tenant_id,
        conn=conn,
    )


def test_feedback_module_persists_verified_outcome_from_lossless_artifact(
    conn, psycopg_url: str
) -> None:
    brief_id = uuid4()
    tenant_id = str(uuid4())
    artifact_id = "test:feedback-runtime-proof"
    _insert_brief(conn, brief_id=brief_id, tenant_id=tenant_id)
    VerificationArtifactRepository(conn).capture(
        tenant_id,
        artifact_id,
        "test",
        {"command": "pytest tests/db/test_feedback_module_db.py", "exit_code": 0},
    )
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id=artifact_id,
                kind="test",
                status="passed",
                source_artifact_ids=(artifact_id,),
            )
        ]
    )

    module = FeedbackModule(conn_factory=lambda: psycopg.connect(psycopg_url))
    acknowledgement = module.submit_verification_result(
        brief_id=str(brief_id),
        verification_payload=verification.to_payload(),
        note="real persistence proof",
        tenant_id=tenant_id,
        idempotency_key="feedback-runtime-proof",
    )

    assert acknowledgement["brief_id"] == str(brief_id)
    assert acknowledgement["tenant_id"] == tenant_id
    assert acknowledgement["outcome"] == "accepted"
    assert acknowledgement["deduplicated"] is False

    retry_acknowledgement = module.submit_verification_result(
        brief_id=str(brief_id),
        verification_payload=verification.to_payload(),
        note="real persistence proof",
        tenant_id=tenant_id,
        idempotency_key="feedback-runtime-proof",
    )
    assert retry_acknowledgement["outcome_id"] == acknowledgement["outcome_id"]
    assert retry_acknowledgement["deduplicated"] is True

    outcome = conn.execute(
        """
        SELECT outcome, verification_payload
        FROM cortex_brief_outcomes
        WHERE id = %s AND tenant_id = %s
        """,
        (acknowledgement["outcome_id"], tenant_id),
    ).fetchone()
    assert outcome == ("accepted", verification.to_payload())

    lifecycle = conn.execute(
        """
        SELECT state, source_artifact_ids
        FROM cortex_verification_lifecycle_events
        WHERE brief_id = %s AND tenant_id = %s
        ORDER BY event_index
        """,
        (str(brief_id), tenant_id),
    ).fetchall()
    assert lifecycle == [
        ("submitted", []),
        ("verifying", []),
        ("accepted", [artifact_id]),
    ]
    assert conn.execute(
        "SELECT count(*) FROM cortex_brief_outcomes WHERE brief_id = %s AND tenant_id = %s",
        (str(brief_id), tenant_id),
    ).fetchone()[0] == 1


def test_feedback_module_rolls_back_outcome_when_artifact_linking_fails(
    conn, psycopg_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bridge failure must not leave an outcome without its evidence linkage."""
    from chips.verifier.brief_artifact_repository import BriefVerificationArtifactRepository

    brief_id = uuid4()
    tenant_id = str(uuid4())
    artifact_id = "test:feedback-atomicity-proof"
    _insert_brief(conn, brief_id=brief_id, tenant_id=tenant_id)
    VerificationArtifactRepository(conn).capture(
        tenant_id,
        artifact_id,
        "test",
        {"command": "pytest tests/db/test_feedback_module_db.py", "exit_code": 0},
    )
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id=artifact_id,
                kind="test",
                status="passed",
                source_artifact_ids=(artifact_id,),
            )
        ]
    )

    def fail_link(*_args, **_kwargs) -> None:
        raise RuntimeError("injected artifact-link failure")

    monkeypatch.setattr(BriefVerificationArtifactRepository, "link", fail_link)
    module = FeedbackModule(conn_factory=lambda: psycopg.connect(psycopg_url))

    with pytest.raises(RuntimeError, match="injected artifact-link failure"):
        module.submit_verification_result(
            brief_id=str(brief_id),
            verification_payload=verification.to_payload(),
            tenant_id=tenant_id,
            idempotency_key="feedback-atomicity-proof",
        )

    assert conn.execute(
        "SELECT count(*) FROM cortex_brief_outcomes WHERE brief_id = %s AND tenant_id = %s",
        (str(brief_id), tenant_id),
    ).fetchone()[0] == 0
    assert conn.execute(
        """
        SELECT count(*)
        FROM cortex_brief_verification_artifacts
        WHERE brief_id = %s AND tenant_id = %s
        """,
        (str(brief_id), tenant_id),
    ).fetchone()[0] == 0
    assert conn.execute(
        """
        SELECT count(*)
        FROM cortex_verification_lifecycle_events
        WHERE brief_id = %s AND tenant_id = %s
        """,
        (str(brief_id), tenant_id),
    ).fetchone()[0] == 0


@pytest.mark.parametrize(
    ("check_status", "expected_outcome"),
    [
        ("failed", "rejected"),
        ("unavailable", "inconclusive"),
        (None, "verification_unavailable"),
    ],
)
def test_feedback_module_persists_each_nonaccepted_terminal_verification_state(
    conn, psycopg_url: str, check_status: str | None, expected_outcome: str
) -> None:
    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id=brief_id, tenant_id=tenant_id)
    rejected_hypothesis_id = (
        "rejected-runtime-hypothesis" if expected_outcome == "rejected" else None
    )
    if rejected_hypothesis_id is not None:
        _persist_rejected_hypothesis(
            conn,
            brief_id=brief_id,
            tenant_id=tenant_id,
            hypothesis_id=rejected_hypothesis_id,
        )

    if check_status is None:
        verification = VerificationResult.from_checks([])
        expected_artifact_ids: list[str] = []
    else:
        artifact_id = f"test:feedback-{check_status}-runtime-proof"
        VerificationArtifactRepository(conn).capture(
            tenant_id,
            artifact_id,
            "test",
            {"status": check_status, "command": "deterministic-test"},
        )
        verification = VerificationResult.from_checks(
            [
                VerificationCheck(
                    check_id=artifact_id,
                    kind="test",
                    status=check_status,  # type: ignore[arg-type]
                    source_artifact_ids=(artifact_id,),
                )
            ]
        )
        expected_artifact_ids = [artifact_id]

    acknowledgement = FeedbackModule(
        conn_factory=lambda: psycopg.connect(psycopg_url)
    ).submit_verification_result(
        brief_id=str(brief_id),
        verification_payload=verification.to_payload(),
        tenant_id=tenant_id,
        idempotency_key=f"feedback-{expected_outcome}-runtime-proof",
        rejected_hypothesis_id=rejected_hypothesis_id,
    )

    assert acknowledgement["outcome"] == expected_outcome
    assert (acknowledgement["candidate_id"] is not None) is (expected_outcome == "rejected")
    assert conn.execute(
        """
        SELECT outcome, verification_payload
        FROM cortex_brief_outcomes
        WHERE id = %s AND tenant_id = %s
        """,
        (acknowledgement["outcome_id"], tenant_id),
    ).fetchone() == (expected_outcome, verification.to_payload())
    assert conn.execute(
        """
        SELECT state, source_artifact_ids
        FROM cortex_verification_lifecycle_events
        WHERE brief_id = %s AND tenant_id = %s
        ORDER BY event_index
        """,
        (str(brief_id), tenant_id),
    ).fetchall() == [
        ("submitted", []),
        ("verifying", []),
        (expected_outcome, expected_artifact_ids),
    ]
