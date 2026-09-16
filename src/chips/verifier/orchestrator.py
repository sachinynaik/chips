"""Deterministic execution of explicitly declared verification work."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import cast

from chips.compiler.verification import VerificationResult
from chips.verifier.execution import (
    PersistableVerificationObservation,
    VerificationArtifactWriter,
    capture_and_assemble_verification_result,
)
from chips.verifier.pyrefly_execution import PyreflyCommand, execute_pyrefly_check
from chips.verifier.test_execution import CommandRunner, TestCommand, execute_test_command


@dataclass(frozen=True)
class VerificationExecutionPlan:
    """The complete deterministic verification work authorized for one run."""

    tenant_id: str
    test_commands: tuple[TestCommand, ...] = ()
    pyrefly_commands: tuple[PyreflyCommand, ...] = ()
    observations: tuple[PersistableVerificationObservation, ...] = ()
    execution_metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.tenant_id, str)
            or not self.tenant_id
            or self.tenant_id != self.tenant_id.strip()
        ):
            raise ValueError("tenant_id must be a nonblank canonical string")
        if not isinstance(self.execution_metadata, Mapping):
            raise ValueError("execution_metadata must be a mapping")
        metadata = dict(self.execution_metadata)
        if any(
            not isinstance(key, str)
            or not key
            or not isinstance(value, str)
            for key, value in metadata.items()
        ):
            raise ValueError("execution_metadata must contain nonempty string keys and values")
        commands = tuple(self.test_commands)
        if not all(isinstance(command, TestCommand) for command in commands):
            raise ValueError("test_commands must contain TestCommand values")
        pyrefly_commands = tuple(self.pyrefly_commands)
        if not all(isinstance(command, PyreflyCommand) for command in pyrefly_commands):
            raise ValueError("pyrefly_commands must contain PyreflyCommand values")
        object.__setattr__(self, "test_commands", commands)
        object.__setattr__(self, "pyrefly_commands", pyrefly_commands)
        object.__setattr__(self, "observations", tuple(self.observations))
        object.__setattr__(self, "execution_metadata", MappingProxyType(metadata))


def _require_unique_check_ids(plan: VerificationExecutionPlan) -> None:
    check_ids = [command.check_id for command in plan.test_commands]
    check_ids.extend(command.check_id for command in plan.pyrefly_commands)
    check_ids.extend(observation.check().check_id for observation in plan.observations)
    if len(check_ids) != len(set(check_ids)):
        raise ValueError("verification check IDs must be unique")


def execute_verification_plan(
    plan: VerificationExecutionPlan,
    *,
    artifact_writer: VerificationArtifactWriter,
    runner: CommandRunner | None = None,
    pyrefly_runner: CommandRunner | None = None,
) -> VerificationResult:
    """Run only declared commands, then persist and assemble observed evidence."""
    _require_unique_check_ids(plan)
    if plan.test_commands:
        if runner is None:
            raise ValueError("explicit command runner is required for test commands")
        test_observations = tuple(
            execute_test_command(command, runner=runner) for command in plan.test_commands
        )
    else:
        test_observations = ()
    if plan.pyrefly_commands:
        if pyrefly_runner is None:
            raise ValueError("explicit command runner is required for Pyrefly commands")
        pyrefly_observations = tuple(
            execute_pyrefly_check(command, runner=pyrefly_runner)
            for command in plan.pyrefly_commands
        )
    else:
        pyrefly_observations = ()
    observations = cast(
        tuple[PersistableVerificationObservation, ...],
        (*test_observations, *pyrefly_observations, *plan.observations),
    )
    return capture_and_assemble_verification_result(
        artifact_writer,
        tenant_id=plan.tenant_id,
        observations=observations,
        execution_metadata=plan.execution_metadata,
    )
