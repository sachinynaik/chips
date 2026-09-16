from __future__ import annotations

import subprocess
from uuid import uuid4


def test_persisted_test_execution_artifact_drives_verified_outcome(conn) -> None:
    from chips.memory.outcome_repository import BriefOutcomeRepository
    from chips.verifier.artifact_repository import VerificationArtifactRepository
    from chips.verifier.test_execution import (
        TestCommand,
        execute_test_command,
    )
    from chips.verifier.execution import capture_and_assemble_verification_result

    tenant_id = str(uuid4())
    brief_id = uuid4()
    conn.execute(
        "INSERT INTO cortex_briefs (brief_id, task, tenant_id) VALUES (%s, %s, %s)",
        (str(brief_id), "prove test artifact lifecycle", tenant_id),
    )
    conn.commit()

    observation = execute_test_command(
        TestCommand(check_id="test:focused", command=("pytest", "-q")),
        runner=lambda *_args, **_kwargs: subprocess.CompletedProcess(
            ("pytest", "-q"), 0, stdout="1 passed\n", stderr=""
        ),
    )
    artifacts = VerificationArtifactRepository(conn)
    verification = capture_and_assemble_verification_result(
        artifacts,
        tenant_id=tenant_id,
        observations=[observation],
        execution_metadata={"runner": "test"},
    )
    outcome = BriefOutcomeRepository(conn).record_with_ack(
        brief_id,
        outcome=verification.outcome,
        tenant_id=tenant_id,
        verification_result=verification,
        source_artifact_resolver=lambda artifact_id: artifacts.resolve(tenant_id, artifact_id),
    )

    assert outcome.outcome == "accepted"
    assert artifacts.resolve(tenant_id, observation.artifact_id) == observation.payload
    states = conn.execute(
        "SELECT state FROM cortex_verification_lifecycle_events WHERE brief_id = %s ORDER BY event_index",
        (brief_id,),
    ).fetchall()
    assert states == [("submitted",), ("verifying",), ("accepted",)]
