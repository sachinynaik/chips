from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from chips.compiler.verification import VerificationCheck, VerificationResult


pytestmark = pytest.mark.timeout(180)


def _insert_brief(conn, *, brief_id, tenant_id: str) -> None:
    conn.execute(
        """
        INSERT INTO cortex_briefs (
            brief_id, task, generated_at, tenant_id, agent_edited_files
        ) VALUES (%s, %s, %s, %s, %s)
        """,
        (str(brief_id), "verification task", datetime.now(timezone.utc), tenant_id, []),
    )
    conn.commit()


def test_verification_lifecycle_appends_one_ordered_terminal_chain(conn):
    from chips.verifier.lifecycle_repository import VerificationLifecycleRepository

    brief_id = uuid4()
    tenant_id = str(uuid4())
    outcome_id = uuid4()
    _insert_brief(conn, brief_id=brief_id, tenant_id=tenant_id)
    repository = VerificationLifecycleRepository(conn)

    verification_id = repository.begin(brief_id=brief_id, tenant_id=tenant_id)
    repository.mark_verifying(verification_id=verification_id, tenant_id=tenant_id)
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
    repository.complete(
        verification_id=verification_id,
        tenant_id=tenant_id,
        verification_result=verification,
        outcome_id=outcome_id,
    )

    rows = conn.execute(
        """
        SELECT event_index, state, source_artifact_ids, verification_payload, outcome_id
        FROM cortex_verification_lifecycle_events
        WHERE verification_id = %s
        ORDER BY event_index ASC
        """,
        (verification_id,),
    ).fetchall()
    assert [row[0:2] for row in rows] == [
        (1, "submitted"),
        (2, "verifying"),
        (3, "accepted"),
    ]
    assert rows[2][2] == ["find:source"]
    assert rows[2][3] == verification.to_payload()
    assert str(rows[2][4]) == str(outcome_id)

    replayed = repository.get_for_brief(brief_id=brief_id, tenant_id=tenant_id)
    assert len(replayed) == 1
    assert replayed[0].verification_id == verification_id
    assert replayed[0].outcome_id == outcome_id
    assert replayed[0].verification_result == verification
    assert [event.state for event in replayed[0].events] == [
        "submitted",
        "verifying",
        "accepted",
    ]

    with pytest.raises(ValueError, match="must be verifying"):
        repository.complete(
            verification_id=verification_id,
            tenant_id=tenant_id,
            verification_result=verification,
            outcome_id=outcome_id,
        )

    with pytest.raises(Exception, match="append-only"):
        conn.execute(
            """
            UPDATE cortex_verification_lifecycle_events
            SET state = 'rejected'
            WHERE verification_id = %s AND event_index = 3
            """,
            (verification_id,),
        )
    conn.rollback()




@pytest.mark.parametrize(
    ("checks", "expected_state"),
    [
        (
            [
                VerificationCheck(
                    check_id="passing",
                    kind="test",
                    status="passed",
                    source_artifact_ids=("find:passing",),
                )
            ],
            "accepted",
        ),
        (
            [
                VerificationCheck(
                    check_id="unavailable",
                    kind="trace",
                    status="unavailable",
                    source_artifact_ids=("span:unavailable",),
                )
            ],
            "inconclusive",
        ),
        ([], "verification_unavailable"),
    ],
)
def test_verified_outcome_lifecycle_persists_every_terminal_state(
    conn, checks, expected_state
):
    from chips.memory.outcome_repository import BriefOutcomeRepository

    brief_id = uuid4()
    tenant_id = str(uuid4())
    _insert_brief(conn, brief_id=brief_id, tenant_id=tenant_id)
    verification = VerificationResult.from_checks(checks)

    outcome_id = BriefOutcomeRepository(conn).record(
        brief_id,
        outcome=verification.outcome,
        tenant_id=tenant_id,
        verification_result=verification,
        source_artifact_resolver=lambda _: {"kind": "lossless"},
    )

    terminal = conn.execute(
        """
        SELECT state, outcome_id, verification_payload
        FROM cortex_verification_lifecycle_events
        WHERE brief_id = %s AND event_index = 3
        """,
        (brief_id,),
    ).fetchone()
    assert terminal is not None
    assert terminal[0] == expected_state
    assert str(terminal[1]) == str(outcome_id)
    assert terminal[2] == verification.to_payload()
