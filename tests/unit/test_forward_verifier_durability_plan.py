from __future__ import annotations

from pathlib import Path

from chips.evaluation.forward_verifier_durability_plan import (
    VERIFIER_DURABILITY_MUTATION_CHECK_ID,
    VERIFIER_DURABILITY_PROPERTY_CHECK_ID,
    VERIFIER_DURABILITY_STATIC_CHECK_ID,
    make_verifier_durability_forward_task,
    make_verifier_durability_forward_verification_plan,
)


def test_durability_plan_is_evaluator_owned_and_verifier_scoped(tmp_path: Path) -> None:
    root = tmp_path / "evaluator"
    artifact_directory = root / "tests" / "evaluation"
    artifact_directory.mkdir(parents=True, exist_ok=True)
    (artifact_directory / "test_forward_verifier_durability_contract.py").write_text("pass")
    (artifact_directory / "run_forward_verifier_durability_mutations.py").write_text("pass")

    plan = make_verifier_durability_forward_verification_plan(
        evaluator_root=root,
        tenant_id="evaluator",
        python_executable="python-evaluator",
        pyrefly_executable="pyrefly-evaluator",
    )

    commands = {command.check_id: command for command in plan.execution_plan.test_commands}
    assert commands[VERIFIER_DURABILITY_PROPERTY_CHECK_ID].command == (
        "python-evaluator",
        str(artifact_directory / "test_forward_verifier_durability_contract.py"),
    )
    assert commands[VERIFIER_DURABILITY_MUTATION_CHECK_ID].command == (
        "python-evaluator",
        str(artifact_directory / "run_forward_verifier_durability_mutations.py"),
    )
    assert plan.execution_plan.pyrefly_commands[0].check_id == VERIFIER_DURABILITY_STATIC_CHECK_ID
    assert plan.execution_plan.pyrefly_commands[0].files == ("src/chips/verifier",)


def test_durability_task_binds_the_immutable_contract() -> None:
    task = make_verifier_durability_forward_task("a" * 40)

    assert task.base_revision == "a" * 40
    assert task.acceptance_contract_artifact_id in task.source_refs
    assert task.requires_property_evidence
    assert task.requires_mutation_evidence
