from __future__ import annotations

from pathlib import Path

import pytest

from chips.evaluation.forward_file_signals_plan import (
    FILE_SIGNALS_FULL_SUITE_CHECK_ID,
    FILE_SIGNALS_MUTATION_CHECK_ID,
    FILE_SIGNALS_PROPERTY_CHECK_ID,
    FILE_SIGNALS_REGRESSION_CHECK_ID,
    FILE_SIGNALS_STATIC_CHECK_ID,
    FILE_SIGNALS_TASK_ID,
    make_file_signals_forward_task,
    make_file_signal_forward_verification_plan,
)


def _evaluator_root(tmp_path: Path) -> Path:
    root = tmp_path / "evaluator"
    scripts = root / "tests" / "evaluation"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "test_forward_file_signals_contract.py").write_text("# property\n")
    (scripts / "run_forward_file_signals_mutations.py").write_text("# mutations\n")
    return root


def test_plan_is_fixed_to_evaluator_owned_property_mutation_and_static_checks(
    tmp_path: Path,
) -> None:
    root = _evaluator_root(tmp_path)

    plan = make_file_signal_forward_verification_plan(
        evaluator_root=root,
        tenant_id="evaluator",
        python_executable="python-evaluator",
        pyrefly_executable="pyrefly-evaluator",
    )

    commands = {command.check_id: command for command in plan.execution_plan.test_commands}
    assert tuple(commands) == (
        FILE_SIGNALS_REGRESSION_CHECK_ID,
        FILE_SIGNALS_FULL_SUITE_CHECK_ID,
        FILE_SIGNALS_PROPERTY_CHECK_ID,
        FILE_SIGNALS_MUTATION_CHECK_ID,
    )
    assert commands[FILE_SIGNALS_REGRESSION_CHECK_ID].command == (
        "python-evaluator",
        "-m",
        "pytest",
        "tests/compiler",
        "tests/mcp",
        "tests/unit/test_context_brief_snapshot.py",
        "-q",
    )
    assert commands[FILE_SIGNALS_FULL_SUITE_CHECK_ID].command == (
        "python-evaluator",
        "-m",
        "pytest",
        "-q",
        "--tb=short",
        "--timeout=30",
    )
    assert commands[FILE_SIGNALS_FULL_SUITE_CHECK_ID].timeout_seconds == 120.0
    assert commands[FILE_SIGNALS_PROPERTY_CHECK_ID].command == (
        "python-evaluator",
        str(root / "tests" / "evaluation" / "test_forward_file_signals_contract.py"),
    )
    assert commands[FILE_SIGNALS_MUTATION_CHECK_ID].command == (
        "python-evaluator",
        str(root / "tests" / "evaluation" / "run_forward_file_signals_mutations.py"),
    )
    assert plan.property_check_ids == (FILE_SIGNALS_PROPERTY_CHECK_ID,)
    assert plan.mutation_check_ids == (FILE_SIGNALS_MUTATION_CHECK_ID,)
    assert plan.execution_plan.pyrefly_commands[0].check_id == FILE_SIGNALS_STATIC_CHECK_ID
    assert plan.execution_plan.pyrefly_commands[0].executable == "pyrefly-evaluator"
    assert plan.execution_plan.pyrefly_commands[0].files == (
        "src/chips/compiler",
        "src/chips/mcp",
    )


def test_plan_fails_closed_when_an_evaluator_artifact_is_missing(tmp_path: Path) -> None:
    root = _evaluator_root(tmp_path)
    (root / "tests" / "evaluation" / "run_forward_file_signals_mutations.py").unlink()

    with pytest.raises(ValueError, match="evaluator artifact is missing"):
        make_file_signal_forward_verification_plan(
            evaluator_root=root,
            tenant_id="evaluator",
        )


def test_task_factory_binds_the_forward_prompt_to_the_evaluator_contract() -> None:
    task = make_file_signals_forward_task("a" * 40)

    assert task.task_id == FILE_SIGNALS_TASK_ID
    assert task.base_revision == "a" * 40
    assert task.requires_property_evidence is True
    assert task.requires_mutation_evidence is True
    assert task.source_refs == (task.acceptance_contract_artifact_id,)
    assert "not_provided" in task.task_text
    assert "not_configured" in task.task_text
