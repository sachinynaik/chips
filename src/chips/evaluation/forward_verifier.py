"""Evaluator-owned verification for isolated forward-pilot worktrees."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from chips.compiler.file_selection import is_admissible_repository_path
from chips.compiler.verification import VerificationResult
from chips.evaluation.forward import ForwardVerificationEvidence
from chips.process_tree import run_killing_tree
from chips.verifier.execution import VerificationArtifactWriter
from chips.verifier.orchestrator import VerificationExecutionPlan, execute_verification_plan
from chips.verifier.pyrefly_execution import PyreflyCommand
from chips.verifier.test_execution import TestCommand


_EVALUATOR_ONLY_ENVIRONMENT_KEYS = frozenset(
    {"CHIPS_DB_URL", "CHIPS_TEST_DB_ROOT_URL", "CHIPS_EVALUATOR_RUN"}
)


@dataclass(frozen=True, slots=True)
class ForwardVerificationPlan:
    """Predeclared evaluator checks and their property/mutation classifications."""

    execution_plan: VerificationExecutionPlan
    property_check_ids: tuple[str, ...] = ()
    mutation_check_ids: tuple[str, ...] = ()
    baseline_check_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        property_ids = _validate_check_ids(
            self.property_check_ids, field_name="property_check_ids"
        )
        mutation_ids = _validate_check_ids(
            self.mutation_check_ids, field_name="mutation_check_ids"
        )
        combined = (*property_ids, *mutation_ids)
        if len(set(combined)) != len(combined):
            raise ValueError("property and mutation check IDs must not contain duplicates")
        declared_test_ids = {
            command.check_id for command in self.execution_plan.test_commands
        }
        unknown = set(combined).difference(declared_test_ids)
        if unknown:
            raise ValueError(
                "property and mutation check IDs must name a declared test command"
            )
        object.__setattr__(self, "property_check_ids", property_ids)
        object.__setattr__(self, "mutation_check_ids", mutation_ids)
        baseline_ids = _validate_check_ids(self.baseline_check_ids, field_name="baseline_check_ids")
        unknown_baseline = set(baseline_ids).difference(declared_test_ids)
        if unknown_baseline:
            raise ValueError("baseline_check_ids must name declared test commands")
        if set(baseline_ids).intersection(combined):
            raise ValueError("baseline checks must not be property or mutation checks")
        object.__setattr__(self, "baseline_check_ids", baseline_ids)


def make_task_scoped_forward_verification_plan(
    *,
    tenant_id: str,
    test_commands: Sequence[TestCommand],
    pyrefly_commands: Sequence[PyreflyCommand],
    property_check_ids: Sequence[str] = (),
    mutation_check_ids: Sequence[str] = (),
    baseline_check_ids: Sequence[str] = (),
    execution_metadata: Mapping[str, Any] | None = None,
) -> ForwardVerificationPlan:
    """Construct an evaluator plan without inheriting another task's scope."""

    return ForwardVerificationPlan(
        execution_plan=VerificationExecutionPlan(
            tenant_id=tenant_id,
            test_commands=tuple(test_commands),
            pyrefly_commands=tuple(pyrefly_commands),
            execution_metadata=dict(execution_metadata or {}),
        ),
        property_check_ids=tuple(property_check_ids),
        mutation_check_ids=tuple(mutation_check_ids),
        baseline_check_ids=tuple(baseline_check_ids),
    )


def execute_forward_verification(
    plan: ForwardVerificationPlan,
    *,
    worktree: Path,
    changed_paths: Sequence[str],
    artifact_writer: VerificationArtifactWriter,
    environment: Mapping[str, str] | None = None,
    run_process: Callable[..., Any] = run_killing_tree,
    execute_plan: Callable[..., VerificationResult] = execute_verification_plan,
) -> ForwardVerificationEvidence:
    """Execute only predeclared checks and preserve their lossless artifacts.

    ``changed_paths`` is captured before verification so the evidence artifact
    and the arm result resolve to one observed pre-verification worktree state.
    """
    paths = _validate_changed_paths(changed_paths)
    changed_path_artifact_id = _capture_changed_paths(
        artifact_writer,
        tenant_id=plan.execution_plan.tenant_id,
        paths=paths,
    )
    if environment is None:
        runner = _worktree_runner(worktree, run_process)
        result = execute_plan(
            plan.execution_plan,
            artifact_writer=artifact_writer,
            runner=runner,
            pyrefly_runner=runner,
        )
        return ForwardVerificationEvidence(
            verification=result,
            property_test_artifact_ids=_artifact_ids_for_checks(
                result, plan.property_check_ids
            ),
            mutation_test_artifact_ids=_artifact_ids_for_checks(
                result, plan.mutation_check_ids
            ),
            changed_path_artifact_id=changed_path_artifact_id,
        )

    external_check_ids = {*plan.property_check_ids, *plan.mutation_check_ids}
    ordinary_plan = replace(
        plan.execution_plan,
        test_commands=tuple(
            command
            for command in plan.execution_plan.test_commands
            if command.check_id not in external_check_ids
        ),
    )
    external_plan = replace(
        plan.execution_plan,
        test_commands=tuple(
            command
            for command in plan.execution_plan.test_commands
            if command.check_id in external_check_ids
        ),
        pyrefly_commands=(),
        observations=(),
    )
    ordinary_runner = _worktree_runner(
        worktree,
        run_process,
        environment=_ordinary_environment(environment),
        strip_environment_keys=_EVALUATOR_ONLY_ENVIRONMENT_KEYS,
    )
    external_runner = _worktree_runner(worktree, run_process, environment=environment)
    ordinary_result = execute_plan(
        ordinary_plan,
        artifact_writer=artifact_writer,
        runner=ordinary_runner,
        pyrefly_runner=ordinary_runner,
    )
    external_result = execute_plan(
        external_plan,
        artifact_writer=artifact_writer,
        runner=external_runner,
        pyrefly_runner=external_runner,
    )
    result = VerificationResult.from_checks(
        (*ordinary_result.checks, *external_result.checks),
        execution_metadata=plan.execution_plan.execution_metadata,
    )
    return ForwardVerificationEvidence(
        verification=result,
        property_test_artifact_ids=_artifact_ids_for_checks(
            result, plan.property_check_ids
        ),
        mutation_test_artifact_ids=_artifact_ids_for_checks(
            result, plan.mutation_check_ids
        ),
        changed_path_artifact_id=changed_path_artifact_id,
    )


def execute_forward_baseline_preflight(
    plan: ForwardVerificationPlan,
    *,
    worktree: Path,
    artifact_writer: VerificationArtifactWriter,
    environment: Mapping[str, str] | None = None,
    run_process: Callable[..., Any] = run_killing_tree,
    execute_plan: Callable[..., VerificationResult] = execute_verification_plan,
) -> VerificationResult:
    """Prove the frozen baseline is viable before dispatching either agent arm.

    Property and mutation checks deliberately describe the requested change and
    are expected to fail on a pre-change baseline. All ordinary regression and
    static checks must instead be accepted before a comparison is meaningful.
    """
    allowed = set(plan.baseline_check_ids)
    if not allowed:
        allowed = {
            command.check_id
            for command in plan.execution_plan.test_commands
            if command.check_id not in {*plan.property_check_ids, *plan.mutation_check_ids}
        }
    preflight_plan = replace(
        plan.execution_plan,
        test_commands=tuple(
            command
            for command in plan.execution_plan.test_commands
            if command.check_id in allowed
        ),
        pyrefly_commands=(),
    )
    if not preflight_plan.test_commands:
        raise ValueError(
            "forward baseline preflight requires at least one ordinary check"
        )
    runner = _worktree_runner(
        worktree,
        run_process,
        environment=_ordinary_environment(environment),
        strip_environment_keys=_EVALUATOR_ONLY_ENVIRONMENT_KEYS,
    )
    return execute_plan(
        preflight_plan,
        artifact_writer=artifact_writer,
        runner=runner,
        pyrefly_runner=runner,
    )


def _validate_check_ids(values: Sequence[str], *, field_name: str) -> tuple[str, ...]:
    identifiers = tuple(values)
    if any(not isinstance(identifier, str) or not identifier.strip() for identifier in identifiers):
        raise ValueError(f"{field_name} must contain nonblank check IDs")
    if len(set(identifiers)) != len(identifiers):
        raise ValueError(f"{field_name} must not contain duplicates")
    return identifiers


def _validate_changed_paths(paths: Sequence[str]) -> tuple[str, ...]:
    if isinstance(paths, str) or not isinstance(paths, (tuple, list)):
        raise ValueError("changed paths must be an ordered path sequence")
    values = tuple(paths)
    if any(not isinstance(path, str) or not is_admissible_repository_path(path) for path in values):
        raise ValueError("changed paths must be repository-relative POSIX paths")
    if len(set(values)) != len(values):
        raise ValueError("changed paths must not contain duplicates")
    return values


def _capture_changed_paths(
    artifact_writer: VerificationArtifactWriter,
    *,
    tenant_id: str,
    paths: tuple[str, ...],
) -> str:
    payload: Mapping[str, object] = {"changed_paths": list(paths)}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    artifact_id = f"forward-changed-paths:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"
    artifact_writer.capture(
        tenant_id,
        artifact_id,
        "forward_changed_paths",
        payload,
    )
    return artifact_id


def _worktree_runner(
    worktree: Path,
    run_process: Callable[..., Any],
    *,
    environment: Mapping[str, str] | None = None,
    strip_environment_keys: frozenset[str] = frozenset(),
) -> Callable[..., Any]:
    def run(command: Sequence[str], **kwargs: Any) -> Any:
        if (
            not isinstance(command, (tuple, list))
            or not command
            or any(not isinstance(argument, str) or not argument for argument in command)
        ):
            raise ValueError("forward verifier commands must be non-empty argument vectors")
        if kwargs.pop("shell", False):
            raise ValueError("forward verifier commands must not use a shell")
        if "cwd" in kwargs:
            raise ValueError("forward verifier command cwd is fixed to its worktree")
        # Tests and static checks must import only the candidate source.  An
        # ambient evaluator ``PYTHONPATH`` can otherwise mix a newer compiler
        # with an older frozen migration/test schema and invalidate a pilot.
        kwargs.pop("env", None)
        child_environment = os.environ.copy()
        for key in strip_environment_keys:
            child_environment.pop(key, None)
        child_environment.update(environment or {})
        child_environment["PYTHONPATH"] = str(worktree / "src")
        return run_process(tuple(command), cwd=worktree, env=child_environment, **kwargs)

    return run


def _ordinary_environment(environment: Mapping[str, str] | None) -> dict[str, str]:
    """Remove evaluator-only inputs from ordinary regression/static checks."""

    return {
        key: value
        for key, value in (environment or {}).items()
        if key not in _EVALUATOR_ONLY_ENVIRONMENT_KEYS
    }


def _artifact_ids_for_checks(
    result: VerificationResult,
    check_ids: Sequence[str],
) -> tuple[str, ...]:
    checks = {check.check_id: check for check in result.checks}
    artifact_ids: list[str] = []
    for check_id in check_ids:
        check = checks.get(check_id)
        if check is None or check.kind != "test" or not check.source_artifact_ids:
            raise ValueError(
                f"forward verifier check {check_id!r} has no cited artifact"
            )
        artifact_ids.extend(check.source_artifact_ids)
    return tuple(artifact_ids)
