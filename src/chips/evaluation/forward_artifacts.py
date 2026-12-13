"""Immutable evidence manifests for forward CHIPS usefulness pilots."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol
from types import MappingProxyType

from chips.compiler.brief_snapshot import context_brief_to_snapshot
from chips.evaluation.execution import AgentExecution
from chips.evaluation.forward import ForwardVerificationEvidence
from chips.evaluation.forward_execution import (
    CounterbalancedForwardPilot,
    ForwardArmResult,
    ForwardPairedResult,
)


class ArtifactCapturer(Protocol):
    """The append-only operation provided by verification artifact storage."""

    def capture(
        self,
        tenant_id: str,
        artifact_id: str,
        source_kind: str,
        payload: Mapping[str, Any],
    ) -> bool: ...


_REPRODUCIBILITY_VALUE = str | int | float | bool


@dataclass(frozen=True, slots=True)
class ForwardPilotReproducibility:
    """Stable, sanitized execution metadata required to replay a pilot."""

    dependency_lock_identity: str
    model_config: Mapping[str, _REPRODUCIBILITY_VALUE]
    harness_config: Mapping[str, _REPRODUCIBILITY_VALUE]
    tool_permissions: tuple[str, ...]
    environment_identity: str
    budget: Mapping[str, int | float]

    def __post_init__(self) -> None:
        _require_nonblank(self.dependency_lock_identity, field_name="dependency_lock_identity")
        _require_nonblank(self.environment_identity, field_name="environment_identity")
        object.__setattr__(self, "model_config", _freeze_metadata(self.model_config, "model_config"))
        object.__setattr__(self, "harness_config", _freeze_metadata(self.harness_config, "harness_config"))
        object.__setattr__(self, "tool_permissions", _freeze_permissions(self.tool_permissions))
        object.__setattr__(self, "budget", _freeze_budget(self.budget))


@dataclass(frozen=True, slots=True)
class ForwardPilotPersistence:
    brief_artifact_id: str
    pilot_artifact_id: str
    brief_captured: bool
    pilot_captured: bool


def _execution_payload(execution: AgentExecution) -> dict[str, int | float | bool | str | None]:
    return {
        "tool_calls": execution.tool_calls,
        "elapsed_seconds": execution.elapsed_seconds,
        "completed": execution.completed,
        "input_tokens": execution.input_tokens,
        "output_tokens": execution.output_tokens,
        "cached_tokens": execution.cached_tokens,
        "tool_errors": execution.tool_errors,
        "repair_loops": execution.repair_loops,
        "trace_artifact_id": execution.trace_artifact_id,
    }


def _verification_payload(evidence: ForwardVerificationEvidence) -> dict[str, Any]:
    return {
        "outcome": evidence.verification.outcome,
        "checks": [
            {
                "check_id": check.check_id,
                "kind": check.kind,
                "status": check.status,
                "source_artifact_ids": list(check.source_artifact_ids),
            }
            for check in evidence.verification.checks
        ],
        "property_test_artifact_ids": list(evidence.property_test_artifact_ids),
        "mutation_test_artifact_ids": list(evidence.mutation_test_artifact_ids),
        "changed_path_artifact_id": evidence.changed_path_artifact_id,
    }


def _arm_payload(result: ForwardArmResult) -> dict[str, Any]:
    return {
        "arm": result.arm,
        "changed_paths": list(result.changed_paths),
        "execution": _execution_payload(result.execution),
        "verification": _verification_payload(result.verification),
        "accepted": result.accepted,
    }


def _paired_payload(result: ForwardPairedResult) -> dict[str, Any]:
    return {
        "arm_order": list(result.arm_order),
        "baseline": _arm_payload(result.baseline),
        "chips": _arm_payload(result.chips),
    }


def _require_nonblank(value: str, *, field_name: str) -> str:
    if not value or not value.strip():
        raise ValueError(f"{field_name} must not be blank")
    return value


def _freeze_metadata(
    values: Mapping[str, _REPRODUCIBILITY_VALUE], field_name: str
) -> Mapping[str, _REPRODUCIBILITY_VALUE]:
    if not values:
        raise ValueError(f"{field_name} must not be empty")
    frozen: dict[str, _REPRODUCIBILITY_VALUE] = {}
    for key, value in values.items():
        _require_nonblank(key, field_name=f"{field_name} key")
        if not isinstance(value, (str, int, float, bool)):
            raise ValueError(f"{field_name} values must be scalar")
        frozen[key] = value
    return MappingProxyType(dict(sorted(frozen.items())))


def _freeze_permissions(permissions: tuple[str, ...]) -> tuple[str, ...]:
    if not permissions or len(set(permissions)) != len(permissions):
        raise ValueError("tool_permissions must contain unique values")
    for permission in permissions:
        _require_nonblank(permission, field_name="tool_permissions entry")
    return tuple(sorted(permissions))


def _freeze_budget(values: Mapping[str, int | float]) -> Mapping[str, int | float]:
    if not values:
        raise ValueError("budget must not be empty")
    frozen: dict[str, int | float] = {}
    for key, value in values.items():
        _require_nonblank(key, field_name="budget key")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError("budget values must be non-negative numbers")
        frozen[key] = value
    return MappingProxyType(dict(sorted(frozen.items())))


def _reproducibility_payload(
    reproducibility: ForwardPilotReproducibility,
) -> dict[str, Any]:
    return {
        "dependency_lock_identity": reproducibility.dependency_lock_identity,
        "model_config": dict(reproducibility.model_config),
        "harness_config": dict(reproducibility.harness_config),
        "tool_permissions": list(reproducibility.tool_permissions),
        "environment_identity": reproducibility.environment_identity,
        "budget": dict(reproducibility.budget),
    }


def persist_forward_pilot(
    repository: ArtifactCapturer,
    *,
    tenant_id: str,
    evaluation_id: str,
    pilot: CounterbalancedForwardPilot,
    reproducibility: ForwardPilotReproducibility,
) -> ForwardPilotPersistence:
    """Persist a replayable forward-pilot input and immutable outcome manifest."""
    _require_nonblank(tenant_id, field_name="tenant_id")
    _require_nonblank(evaluation_id, field_name="evaluation_id")

    persisted_brief = pilot.persisted_brief
    if persisted_brief.compiler_revision != pilot.task.base_revision:
        raise ValueError("forward pilot persistence requires matching compiler_revision provenance")
    brief_artifact_id = f"forward-brief:{persisted_brief.brief.brief_id}"
    brief_captured = repository.capture(
        tenant_id,
        brief_artifact_id,
        "forward_pilot_brief",
        context_brief_to_snapshot(persisted_brief.brief),
    )

    pilot_artifact_id = f"forward-pilot:{evaluation_id}"
    comparison = pilot.comparison
    pilot_captured = repository.capture(
        tenant_id,
        pilot_artifact_id,
        "forward_pilot_result",
        {
            "schema_version": 1,
            "brief_artifact_id": brief_artifact_id,
            "compiler_revision": persisted_brief.compiler_revision,
            "reproducibility": _reproducibility_payload(reproducibility),
            "task": {
                "task_id": pilot.task.task_id,
                "task_text": pilot.task.task_text,
                "base_revision": pilot.task.base_revision,
                "acceptance_contract_artifact_id": pilot.task.acceptance_contract_artifact_id,
                "task_kind": pilot.task.task_kind,
                "source_refs": list(pilot.task.source_refs),
                "requires_property_evidence": pilot.task.requires_property_evidence,
                "requires_mutation_evidence": pilot.task.requires_mutation_evidence,
            },
            "runs": [
                _paired_payload(pilot.baseline_then_chips),
                _paired_payload(pilot.chips_then_baseline),
            ],
            "comparison": {
                "acceptance_delta": comparison.acceptance_delta,
                "tool_calls_delta": comparison.tool_calls_delta,
                "elapsed_seconds_delta": comparison.elapsed_seconds_delta,
                "input_tokens_delta": comparison.input_tokens_delta,
                "output_tokens_delta": comparison.output_tokens_delta,
                "cached_tokens_delta": comparison.cached_tokens_delta,
                "tool_errors_delta": comparison.tool_errors_delta,
                "repair_loops_delta": comparison.repair_loops_delta,
            },
        },
    )
    return ForwardPilotPersistence(
        brief_artifact_id=brief_artifact_id,
        pilot_artifact_id=pilot_artifact_id,
        brief_captured=brief_captured,
        pilot_captured=pilot_captured,
    )
