"""Opt-in proof for Pyrefly observed-finding capture."""

from __future__ import annotations

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import psycopg
import pytest

from chips.compiler.builder import BriefBuilder
from chips.compiler.constraint_repository import ConstraintRepository
from chips.compiler.models import SourceStatus
from chips.mcp.tools.hypotheses import review_constraint_candidate
from chips.verifier.artifact_repository import VerificationArtifactRepository
from chips.verifier.orchestrator import VerificationExecutionPlan, execute_verification_plan
from chips.verifier.pyrefly_execution import PyreflyCommand, execute_pyrefly_check
from chips.verifier.static_finding_observation import persist_static_finding_observation


def _project_relative(path: Path) -> str:
    return path.resolve().relative_to(Path.cwd().resolve()).as_posix()


from chips.mcp.modules.feedback import FeedbackModule
from chips.mcp.tools.hypotheses import submit_hypotheses


def test_real_pyrefly_finding_persists_as_immutable_artifact(conn, tmp_path) -> None:
    executable = os.getenv("CHIPS_TEST_PYREFLY_EXECUTABLE")
    if not executable:
        pytest.skip("real Pyrefly runtime proof is not configured")

    source = Path(tmp_path) / "invalid_assignment.py"
    source.write_text('value: int = "not-an-int"\n', encoding="utf-8")
    observation = execute_pyrefly_check(
        PyreflyCommand(
            check_id="pyrefly:runtime-invalid-assignment",
            files=(_project_relative(source),),
            executable=executable,
            config_path="pyrefly.toml",
        )
    )

    assert observation.is_present is True
    assert observation.check().status == "failed"
    raw_diagnostics = observation.payload["finding_payload"]["raw_diagnostics_json"]
    assert str(Path.cwd().resolve()) not in (raw_diagnostics or "")
    repository = VerificationArtifactRepository(conn)
    assert persist_static_finding_observation(
        repository,
        tenant_id="runtime-pyrefly",
        observation=observation,
    )
    assert repository.resolve("runtime-pyrefly", observation.artifact_id) == observation.payload
    row = conn.execute(
        """
        SELECT source_kind
        FROM cortex_verification_artifacts
        WHERE tenant_id = %s AND artifact_id = %s
        """,
        ("runtime-pyrefly", observation.artifact_id),
    ).fetchone()
    assert row == ("static_finding",)


def test_real_pyrefly_finding_closes_a_rejected_outcome_for_human_review(
    conn, psycopg_url: str, tmp_path
) -> None:
    executable = os.getenv("CHIPS_TEST_PYREFLY_EXECUTABLE")
    if not executable:
        pytest.skip("real Pyrefly runtime proof is not configured")

    tenant_id = str(uuid4())
    brief_id = uuid4()
    conn.execute(
        """
        INSERT INTO cortex_briefs (brief_id, task, scope, generated_at, tenant_id, agent_edited_files)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (
            str(brief_id),
            "Repair a deterministic static finding.",
            "runtime-pyrefly",
            datetime.now(timezone.utc),
            tenant_id,
            [],
        ),
    )
    conn.commit()
    hypothesis_id = "runtime-pyrefly-rejected-hypothesis"
    submit_hypotheses(
        evidence_bundle={
            "bundle_id": str(brief_id),
            "constraints": [],
            "evidence": [
                {
                    "evidence_id": "mem:runtime-pyrefly",
                    "kind": "memory",
                    "label": "Runtime static evidence",
                    "text": "Pyrefly observed a deterministic finding.",
                    "weight": 1.0,
                }
            ],
        },
        hypotheses=[
            {
                "hypothesis_id": hypothesis_id,
                "claim": "The proposal leaves a static type failure.",
                "mechanism": "Pyrefly reports the persisted finding.",
                "cited_evidence": ["mem:runtime-pyrefly"],
            }
        ],
        tenant_id=tenant_id,
        conn=conn,
    )
    source = Path(tmp_path) / "invalid_outcome_assignment.py"
    source.write_text('value: int = "not-an-int"\n', encoding="utf-8")
    command = PyreflyCommand(
        check_id="pyrefly:runtime-outcome-invalid-assignment",
        files=(_project_relative(source),),
        executable=executable,
        config_path="pyrefly.toml",
    )
    verification = execute_verification_plan(
        VerificationExecutionPlan(
            tenant_id=tenant_id,
            pyrefly_commands=(command,),
            execution_metadata={"source": "pyrefly-runtime"},
        ),
        artifact_writer=VerificationArtifactRepository(conn),
        pyrefly_runner=subprocess.run,
    )

    assert verification.outcome == "rejected"
    acknowledgement = FeedbackModule(
        conn_factory=lambda: psycopg.connect(psycopg_url)
    ).submit_verification_result(
        brief_id=str(brief_id),
        verification_payload=verification.to_payload(),
        tenant_id=tenant_id,
        idempotency_key="runtime-pyrefly-rejected-outcome",
        rejected_hypothesis_id=hypothesis_id,
    )

    assert acknowledgement["outcome"] == "rejected"
    assert acknowledgement["candidate_id"] is not None
    assert conn.execute(
        """
        SELECT artifact_id
        FROM cortex_brief_verification_artifacts
        WHERE brief_id = %s AND tenant_id = %s
        """,
        (str(brief_id), tenant_id),
    ).fetchall() == [(verification.checks[0].source_artifact_ids[0],)]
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
        ("rejected", list(verification.checks[0].source_artifact_ids)),
    ]

    reviewed = review_constraint_candidate(
        conn,
        candidate_id=acknowledgement["candidate_id"],
        resolution="promoted",
        tenant_id=tenant_id,
    )
    assert reviewed["created_constraint"] is True
    learned = ConstraintRepository(conn).for_scope("runtime-pyrefly", tenant_id=tenant_id)
    assert len(learned) == 1

    embedder = MagicMock()
    embedder.embed.return_value = [0.1] * 768
    compressor = MagicMock()
    compressor.compress_with_trace.return_value = ("compressed", [])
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
        later_brief = BriefBuilder(conn, embedder, compressor).build(
            "Repair the Pyrefly regression.",
            scope="runtime-pyrefly",
            tenant_id=tenant_id,
        )

    assert later_brief.evidence_bundle is not None
    assert later_brief.evidence_bundle.by_id(f"con:{learned[0].id}") is not None
    assert any("KNOWN ISSUE" in item for item in later_brief.hard_constraints)
