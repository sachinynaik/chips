from __future__ import annotations

from pathlib import Path

import pytest

from chips.evaluation.forward_requirement_coverage_plan import (
    REQUIREMENT_COVERAGE_CONTRACT_ARTIFACT_ID,
    REQUIREMENT_COVERAGE_FULL_SUITE_CHECK_ID,
    REQUIREMENT_COVERAGE_MUTATION_CHECK_ID,
    REQUIREMENT_COVERAGE_PROPERTY_CHECK_ID,
    REQUIREMENT_COVERAGE_REGRESSION_CHECK_ID,
    REQUIREMENT_COVERAGE_STATIC_CHECK_ID,
    REQUIREMENT_COVERAGE_TASK_ID,
    make_requirement_coverage_forward_task,
    make_requirement_coverage_forward_verification_plan,
)


def _write_artifacts(root: Path) -> None:
    evaluation = root / "tests" / "evaluation"
    evaluation.mkdir(parents=True, exist_ok=True)
    (evaluation / "test_forward_requirement_coverage_v2_contract.py").write_text("# contract\n")
    (evaluation / "run_forward_requirement_coverage_v2_mutations.py").write_text("# mutations\n")


def test_requirement_coverage_task_is_immutable_and_requires_adversarial_evidence() -> None:
    task = make_requirement_coverage_forward_task("a" * 40)

    assert task.task_id == REQUIREMENT_COVERAGE_TASK_ID
    assert task.base_revision == "a" * 40
    assert task.acceptance_contract_artifact_id == REQUIREMENT_COVERAGE_CONTRACT_ARTIFACT_ID
    assert task.task_kind == "feature"
    assert task.requires_property_evidence is True
    assert task.requires_mutation_evidence is True
    assert "optional `requirements: list[str] | None`" in task.task_text


def test_requirement_coverage_plan_declares_independent_complete_checks(tmp_path: Path) -> None:
    _write_artifacts(tmp_path)

    plan = make_requirement_coverage_forward_verification_plan(
        evaluator_root=tmp_path,
        tenant_id="evaluation-tenant",
        python_executable="python-evaluator",
        pyrefly_executable="pyrefly-evaluator",
    )

    tests = {command.check_id: command for command in plan.execution_plan.test_commands}
    assert set(tests) == {
        REQUIREMENT_COVERAGE_REGRESSION_CHECK_ID,
        REQUIREMENT_COVERAGE_FULL_SUITE_CHECK_ID,
        REQUIREMENT_COVERAGE_PROPERTY_CHECK_ID,
        REQUIREMENT_COVERAGE_MUTATION_CHECK_ID,
    }
    assert tests[REQUIREMENT_COVERAGE_PROPERTY_CHECK_ID].command == (
        "python-evaluator",
        "-m",
        "pytest",
        str(tmp_path / "tests" / "evaluation" / "test_forward_requirement_coverage_v2_contract.py"),
        "-q",
    )
    assert tests[REQUIREMENT_COVERAGE_MUTATION_CHECK_ID].command == (
        "python-evaluator",
        str(tmp_path / "tests" / "evaluation" / "run_forward_requirement_coverage_v2_mutations.py"),
    )
    assert plan.property_check_ids == (REQUIREMENT_COVERAGE_PROPERTY_CHECK_ID,)
    assert plan.mutation_check_ids == (REQUIREMENT_COVERAGE_MUTATION_CHECK_ID,)
    assert plan.baseline_check_ids == (
        REQUIREMENT_COVERAGE_REGRESSION_CHECK_ID,
        REQUIREMENT_COVERAGE_FULL_SUITE_CHECK_ID,
    )
    assert plan.execution_plan.pyrefly_commands[0].check_id == REQUIREMENT_COVERAGE_STATIC_CHECK_ID
    assert plan.execution_plan.pyrefly_commands[0].files == ("src/chips/compiler", "src/chips/mcp")


def test_requirement_coverage_plan_fails_closed_when_evaluator_artifact_is_missing(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="required evaluator artifact is missing"):
        make_requirement_coverage_forward_verification_plan(
            evaluator_root=tmp_path,
            tenant_id="evaluation-tenant",
        )
