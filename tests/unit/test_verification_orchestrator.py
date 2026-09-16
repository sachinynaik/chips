from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, call
from pathlib import Path

import pytest


def test_orchestrator_executes_declared_tests_and_captures_all_lossless_observations() -> None:
    from chips.verifier.orchestrator import (
        VerificationExecutionPlan,
        execute_verification_plan,
    )
    from chips.verifier.rule_observation import RuleEvaluationObservation
    from chips.verifier.test_execution import TestCommand

    rule = RuleEvaluationObservation(
        check_id="rule:payment-before-inventory",
        rule_id="gorule-104",
        satisfied=True,
        payload={"decision": "allow"},
    )
    plan = VerificationExecutionPlan(
        tenant_id="tenant-a",
        test_commands=(TestCommand(check_id="test:focused", command=("pytest", "-q")),),
        observations=(rule,),
        execution_metadata={"runner": "trusted-local"},
    )
    artifact_writer = MagicMock()

    def runner(*args, **kwargs):
        assert args == (("pytest", "-q"),)
        assert kwargs["timeout"] == 60.0
        return subprocess.CompletedProcess(args[0], 0, stdout="1 passed\n", stderr="")

    result = execute_verification_plan(plan, artifact_writer=artifact_writer, runner=runner)

    assert result.outcome == "accepted"
    assert [check.check_id for check in result.checks] == [
        "rule:payment-before-inventory",
        "test:focused",
    ]
    artifact_writer.capture.assert_has_calls(
        [
            call(
                "tenant-a",
                result.checks[1].source_artifact_ids[0],
                "test_execution",
                {
                    "command": ["pytest", "-q"],
                    "exit_code": 0,
                    "stderr": "",
                    "stdout": "1 passed\n",
                    "timed_out": False,
                },
            ),
            call("tenant-a", rule.artifact_id, "rule_evaluation", rule.payload),
        ]
    )


def test_orchestrator_executes_declared_pyrefly_check_as_static_finding() -> None:
    from chips.verifier.orchestrator import (
        VerificationExecutionPlan,
        execute_verification_plan,
    )
    from chips.verifier.pyrefly_execution import PyreflyCommand

    command = PyreflyCommand(check_id="pyrefly:auth", files=("src/auth.py",))
    artifact_writer = MagicMock()

    def runner(arguments, **_kwargs):
        output_path = Path(arguments[arguments.index("--output") + 1])
        output_path.write_text('{"errors":[{"name":"bad-assignment"}]}', encoding="utf-8")
        return subprocess.CompletedProcess(arguments, 1, stdout="", stderr="")

    result = execute_verification_plan(
        VerificationExecutionPlan(
            tenant_id="tenant-a",
            pyrefly_commands=(command,),
        ),
        artifact_writer=artifact_writer,
        pyrefly_runner=runner,
    )

    assert result.outcome == "rejected"
    assert result.checks[0].kind == "finding"
    capture_args = artifact_writer.capture.call_args.args
    assert capture_args[:3] == ("tenant-a", result.checks[0].source_artifact_ids[0], "static_finding")
    assert capture_args[3]["finding_payload"]["diagnostics"] == [{"name": "bad-assignment"}]


def test_orchestrator_rejects_duplicate_pyrefly_check_before_execution() -> None:
    from chips.verifier.orchestrator import (
        VerificationExecutionPlan,
        execute_verification_plan,
    )
    from chips.verifier.pyrefly_execution import PyreflyCommand
    from chips.verifier.test_execution import TestCommand

    runner = MagicMock()
    with pytest.raises(ValueError, match="verification check IDs must be unique"):
        execute_verification_plan(
            VerificationExecutionPlan(
                tenant_id="tenant-a",
                pyrefly_commands=(
                    PyreflyCommand(check_id="check:duplicate", files=("src/a.py",)),
                ),
                test_commands=(
                    TestCommand(check_id="check:duplicate", command=("pytest", "-q")),
                ),
            ),
            artifact_writer=MagicMock(),
            runner=runner,
        )

    runner.assert_not_called()


def test_orchestrator_requires_an_explicit_runner_for_pyrefly_execution() -> None:
    from chips.verifier.orchestrator import (
        VerificationExecutionPlan,
        execute_verification_plan,
    )
    from chips.verifier.pyrefly_execution import PyreflyCommand

    with pytest.raises(ValueError, match="explicit command runner is required for Pyrefly"):
        execute_verification_plan(
            VerificationExecutionPlan(
                tenant_id="tenant-a",
                pyrefly_commands=(
                    PyreflyCommand(check_id="pyrefly:must-not-run", files=("src/a.py",)),
                ),
            ),
            artifact_writer=MagicMock(),
        )


def test_orchestrator_rejects_duplicate_check_ids_before_running_commands() -> None:
    from chips.verifier.orchestrator import (
        VerificationExecutionPlan,
        execute_verification_plan,
    )
    from chips.verifier.rule_observation import RuleEvaluationObservation
    from chips.verifier.test_execution import TestCommand

    plan = VerificationExecutionPlan(
        tenant_id="tenant-a",
        test_commands=(TestCommand(check_id="check:duplicate", command=("pytest", "-q")),),
        observations=(
            RuleEvaluationObservation(
                check_id="check:duplicate",
                rule_id="gorule-104",
                satisfied=True,
                payload={"decision": "allow"},
            ),
        ),
    )
    artifact_writer = MagicMock()
    runner = MagicMock()

    with pytest.raises(ValueError, match="verification check IDs must be unique"):
        execute_verification_plan(plan, artifact_writer=artifact_writer, runner=runner)

    runner.assert_not_called()
    artifact_writer.capture.assert_not_called()


def test_orchestrator_without_observations_is_explicitly_unavailable() -> None:
    from chips.verifier.orchestrator import (
        VerificationExecutionPlan,
        execute_verification_plan,
    )

    artifact_writer = MagicMock()

    result = execute_verification_plan(
        VerificationExecutionPlan(tenant_id="tenant-a"),
        artifact_writer=artifact_writer,
    )

    assert result.outcome == "verification_unavailable"
    artifact_writer.capture.assert_not_called()


def test_orchestrator_persists_missing_test_runner_as_inconclusive_with_unavailable_check() -> None:
    from chips.verifier.orchestrator import (
        VerificationExecutionPlan,
        execute_verification_plan,
    )
    from chips.verifier.test_execution import TestCommand

    artifact_writer = MagicMock()

    def runner(*_args, **_kwargs):
        raise FileNotFoundError(2, "No such file or directory", "pytest")

    result = execute_verification_plan(
        VerificationExecutionPlan(
            tenant_id="tenant-a",
            test_commands=(
                TestCommand(check_id="test:missing-runner", command=("pytest", "-q")),
            ),
        ),
        artifact_writer=artifact_writer,
        runner=runner,
    )

    assert result.outcome == "inconclusive"
    assert result.checks[0].status == "unavailable"
    artifact_writer.capture.assert_called_once()
    captured = artifact_writer.capture.call_args.args
    assert captured[:3] == ("tenant-a", result.checks[0].source_artifact_ids[0], "test_execution")
    assert captured[3]["stderr"] == "[Errno 2] No such file or directory: 'pytest'"


def test_execution_plan_rejects_noncanonical_tenant_ids() -> None:
    from chips.verifier.orchestrator import VerificationExecutionPlan

    with pytest.raises(ValueError, match="tenant_id must be a nonblank canonical string"):
        VerificationExecutionPlan(tenant_id=" tenant-a ")


def test_execution_plan_freezes_caller_owned_collections() -> None:
    from chips.verifier.orchestrator import VerificationExecutionPlan
    from chips.verifier.test_execution import TestCommand

    commands = [TestCommand(check_id="test:focused", command=("pytest", "-q"))]
    metadata = {"runner": "trusted-local"}

    plan = VerificationExecutionPlan(
        tenant_id="tenant-a",
        test_commands=commands,  # type: ignore[arg-type]
        execution_metadata=metadata,
    )
    commands.clear()
    metadata["runner"] = "mutated"

    assert tuple(command.check_id for command in plan.test_commands) == ("test:focused",)
    assert plan.execution_metadata == {"runner": "trusted-local"}


def test_execution_plan_rejects_non_test_command_entries_before_execution() -> None:
    from chips.verifier.orchestrator import VerificationExecutionPlan

    with pytest.raises(ValueError, match="test_commands must contain TestCommand values"):
        VerificationExecutionPlan(
            tenant_id="tenant-a",
            test_commands=("pytest -q",),  # type: ignore[arg-type]
        )


def test_orchestrator_requires_an_explicit_runner_for_command_execution() -> None:
    from chips.verifier.orchestrator import (
        VerificationExecutionPlan,
        execute_verification_plan,
    )
    from chips.verifier.test_execution import TestCommand

    with pytest.raises(ValueError, match="explicit command runner is required"):
        execute_verification_plan(
            VerificationExecutionPlan(
                tenant_id="tenant-a",
                test_commands=(
                    TestCommand(
                        check_id="test:must-not-run",
                        command=("chips-command-must-not-run",),
                    ),
                ),
            ),
            artifact_writer=MagicMock(),
        )
