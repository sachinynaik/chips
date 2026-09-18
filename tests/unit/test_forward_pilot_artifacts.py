from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from chips.compiler.models import ContextBrief, RetrievedItems
from chips.compiler.verification import VerificationCheck, VerificationResult
from chips.evaluation.execution import AgentExecution
from chips.evaluation.forward import ForwardTask, ForwardVerificationEvidence, PersistedBrief
from chips.evaluation.forward_artifacts import (
    ForwardPilotReproducibility,
    persist_forward_pilot,
)
from chips.evaluation.forward_execution import (
    CounterbalancedForwardPilot,
    ForwardArmResult,
    ForwardCounterbalancedComparison,
    ForwardPairedResult,
)


class _ArtifactRepository:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, dict]] = []

    def capture(self, tenant_id: str, artifact_id: str, source_kind: str, payload: dict) -> bool:
        self.calls.append((tenant_id, artifact_id, source_kind, payload))
        return True


def _pilot() -> CounterbalancedForwardPilot:
    task = ForwardTask(
        task_id="forward-pilot-artifacts",
        task_text="Add durable forward-pilot evidence.",
        base_revision="base-sha",
        acceptance_contract_artifact_id="contract:forward-pilot-artifacts",
        task_kind="feature",
        source_refs=("issue:forward-pilot-artifacts",),
        requires_property_evidence=True,
        requires_mutation_evidence=True,
    )


    brief = ContextBrief(
        brief_id=uuid4(),
        task=task.task_text,
        scope="evaluation",
        generated_at=datetime.now(UTC),
        latency_ms=1,
        task_kind=task.task_kind,
        retrieved=RetrievedItems(),
        ranked_signals=[],
        hard_constraints=["MUST NOT: infer missing telemetry"],
        compressed_context="Evidence context",
    )
    persisted_brief = PersistedBrief(
        task=task,
        brief=brief,
        base_revision=task.base_revision,
        brief_artifact_id=f"brief:{brief.brief_id}",
        compiler_revision=task.base_revision,
    )
    verification = VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="acceptance",
                kind="test",
                status="passed",
                source_artifact_ids=("property:one", "mutation:one"),
            )
        ]
    )
    evidence = ForwardVerificationEvidence(
        verification=verification,
        property_test_artifact_ids=("property:one",),
        mutation_test_artifact_ids=("mutation:one",),
        changed_path_artifact_id="paths:one",
    )
    baseline = ForwardArmResult(
        arm="baseline",
        changed_paths=("src/chips/evaluation/forward.py",),
        execution=AgentExecution(
            2, 1.0, True, input_tokens=5, tool_errors=1, trace_artifact_id="forward-agent-trace:baseline"
        ),
        verification=evidence,
        accepted=True,
    )
    chips = ForwardArmResult(
        arm="chips",
        changed_paths=("src/chips/evaluation/forward.py",),
        execution=AgentExecution(1, 0.5, True, input_tokens=4, tool_errors=0),
        verification=evidence,
        accepted=True,
    )
    paired = ForwardPairedResult(baseline=baseline, chips=chips, arm_order=("baseline", "chips"))
    reverse = ForwardPairedResult(baseline=baseline, chips=chips, arm_order=("chips", "baseline"))
    return CounterbalancedForwardPilot(
        task=task,
        persisted_brief=persisted_brief,
        baseline_then_chips=paired,
        chips_then_baseline=reverse,
        comparison=ForwardCounterbalancedComparison(
            acceptance_delta=0.0,
            tool_calls_delta=-1.0,
            elapsed_seconds_delta=-0.5,
            input_tokens_delta=-1.0,
            tool_errors_delta=-1.0,
        ),
    )


def _reproducibility() -> ForwardPilotReproducibility:
    return ForwardPilotReproducibility(
        dependency_lock_identity="sha256:dependency-lock",
        model_config={"model": "gpt-test", "reasoning_effort": "high"},
        harness_config={"runner": "codex-exec-jsonl", "version": "test"},
        tool_permissions=("read", "write", "test"),
        environment_identity="sha256:isolated-environment",
        budget={"max_seconds": 600, "max_tokens": 100_000},
    )


def test_persist_forward_pilot_records_lossless_brief_and_result_manifest() -> None:
    repository = _ArtifactRepository()
    pilot = _pilot()

    result = persist_forward_pilot(
        repository,
        tenant_id="tenant-a",
        evaluation_id="evaluation-1",
        pilot=pilot,
        reproducibility=_reproducibility(),
    )

    assert result.brief_captured is True
    assert result.pilot_captured is True
    assert [call[1] for call in repository.calls] == [
        f"forward-brief:{pilot.persisted_brief.brief.brief_id}",
        "forward-pilot:evaluation-1",
    ]
    brief_payload = repository.calls[0][3]
    assert brief_payload["brief_id"] == str(pilot.persisted_brief.brief.brief_id)
    assert brief_payload["compressed_context"] == "Evidence context"
    manifest = repository.calls[1][3]
    assert manifest["brief_artifact_id"] == f"forward-brief:{pilot.persisted_brief.brief.brief_id}"
    assert manifest["task"]["base_revision"] == "base-sha"
    assert manifest["compiler_revision"] == "base-sha"
    assert manifest["runs"][0]["baseline"]["execution"]["tool_errors"] == 1
    assert manifest["runs"][0]["baseline"]["execution"]["trace_artifact_id"] == "forward-agent-trace:baseline"
    assert manifest["runs"][0]["baseline"]["verification"]["property_test_artifact_ids"] == [
        "property:one"
    ]
    assert manifest["comparison"]["repair_loops_delta"] is None
    assert manifest["reproducibility"] == {
        "dependency_lock_identity": "sha256:dependency-lock",
        "model_config": {"model": "gpt-test", "reasoning_effort": "high"},
        "harness_config": {"runner": "codex-exec-jsonl", "version": "test"},
        "tool_permissions": ["read", "test", "write"],
        "environment_identity": "sha256:isolated-environment",
        "budget": {"max_seconds": 600, "max_tokens": 100_000},
    }


def test_persist_forward_pilot_rejects_missing_compiler_provenance() -> None:
    pilot = _pilot()
    pilot_without_provenance = replace(
        pilot,
        persisted_brief=replace(pilot.persisted_brief, compiler_revision=None),
    )

    with pytest.raises(ValueError, match="compiler_revision"):
        persist_forward_pilot(
            _ArtifactRepository(),
            tenant_id="tenant-a",
            evaluation_id="evaluation-1",
            pilot=pilot_without_provenance,
            reproducibility=_reproducibility(),
        )


def test_reproducibility_metadata_is_canonical_and_defensively_frozen() -> None:
    model_config = {"z": True, "a": "model"}
    reproducibility = ForwardPilotReproducibility(
        dependency_lock_identity="lock:one",
        model_config=model_config,
        harness_config={"version": 1},
        tool_permissions=("write", "read"),
        environment_identity="environment:one",
        budget={"max_tokens": 100, "max_seconds": 10},
    )
    model_config["new"] = "must-not-leak"

    assert dict(reproducibility.model_config) == {"a": "model", "z": True}
    assert reproducibility.tool_permissions == ("read", "write")
    assert dict(reproducibility.budget) == {"max_seconds": 10, "max_tokens": 100}
    with pytest.raises(TypeError):
        reproducibility.model_config["new"] = "must-not-write"  # type: ignore[index]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"dependency_lock_identity": " "}, "dependency_lock_identity must not be blank"),
        ({"tool_permissions": ("read", "read")}, "tool_permissions must contain unique values"),
        ({"budget": {"max_seconds": -1}}, "budget values must be non-negative numbers"),
    ],
)
def test_reproducibility_rejects_non_replayable_metadata(
    kwargs: dict[str, object], message: str
) -> None:
    values: dict[str, object] = {
        "dependency_lock_identity": "lock:one",
        "model_config": {"model": "test"},
        "harness_config": {"runner": "test"},
        "tool_permissions": ("read",),
        "environment_identity": "environment:one",
        "budget": {"max_seconds": 1},
    }
    values.update(kwargs)

    with pytest.raises(ValueError, match=message):
        ForwardPilotReproducibility(**values)  # type: ignore[arg-type]
