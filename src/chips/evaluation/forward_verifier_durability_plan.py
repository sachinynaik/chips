"""Fixed evaluator-owned verification plan for the durability forward pilot."""

from __future__ import annotations

from pathlib import Path
import sys

from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_verifier import (
    ForwardVerificationPlan,
    make_task_scoped_forward_verification_plan,
)
from chips.verifier.pyrefly_execution import PyreflyCommand
from chips.verifier.test_execution import TestCommand


VERIFIER_DURABILITY_PROPERTY_CHECK_ID = "forward-verifier-durability-property"
VERIFIER_DURABILITY_MUTATION_CHECK_ID = "forward-verifier-durability-mutations"
VERIFIER_DURABILITY_STATIC_CHECK_ID = "forward-verifier-durability-static"
VERIFIER_DURABILITY_REGRESSION_CHECK_ID = "forward-verifier-durability-regression"
VERIFIER_DURABILITY_FULL_SUITE_CHECK_ID = "forward-verifier-durability-full-suite"
VERIFIER_DURABILITY_TASK_ID = "forward-verifier-durability-adverse-events-v1"
VERIFIER_DURABILITY_CONTRACT_ARTIFACT_ID = (
    "contract:forward-verifier-durability-adverse-events-v1"
)

_TASK_TEXT = (
    "Add deterministic adverse-event retrieval for the durability verifier. "
    "For requested files, return one event per matching revert or defect/hotfix "
    "commit inside the half-open observation window, tenant-scope the query, "
    "and preserve deterministic ordering. The pure durability label must remain "
    "unknown without outcome files, bad for an in-window adverse event, good "
    "only after a mature clean window, and unknown while the window is immature."
)
_PROPERTY_ARTIFACT = Path("tests/evaluation/test_forward_verifier_durability_contract.py")
_MUTATION_ARTIFACT = Path("tests/evaluation/run_forward_verifier_durability_mutations.py")
_STATIC_FILES = ("src/chips/verifier",)


def make_verifier_durability_forward_task(base_revision: str) -> ForwardTask:
    """Build the immutable task declaration cited by the evaluator contract."""

    return ForwardTask(
        task_id=VERIFIER_DURABILITY_TASK_ID,
        task_text=_TASK_TEXT,
        base_revision=base_revision,
        acceptance_contract_artifact_id=VERIFIER_DURABILITY_CONTRACT_ARTIFACT_ID,
        task_kind="feature",
        source_refs=(VERIFIER_DURABILITY_CONTRACT_ARTIFACT_ID,),
        requires_property_evidence=True,
        requires_mutation_evidence=True,
    )


def make_verifier_durability_forward_verification_plan(
    *,
    evaluator_root: Path,
    tenant_id: str,
    python_executable: str = sys.executable,
    pyrefly_executable: str = "pyrefly",
) -> ForwardVerificationPlan:
    """Declare evaluator-owned, verifier-scoped checks independently of agents."""

    property_artifact = _require_evaluator_artifact(evaluator_root, _PROPERTY_ARTIFACT)
    mutation_artifact = _require_evaluator_artifact(evaluator_root, _MUTATION_ARTIFACT)
    return make_task_scoped_forward_verification_plan(
        tenant_id=tenant_id,
        test_commands=(
            TestCommand(
                VERIFIER_DURABILITY_REGRESSION_CHECK_ID,
                (
                    python_executable,
                    "-m",
                    "pytest",
                    "tests/verifier/test_adverse_events.py",
                    "tests/verifier/test_durability.py",
                    "tests/verifier/test_verifier_skeleton.py",
                    "tests/unit/test_verifier_shadow_durability.py",
                    "-q",
                ),
                timeout_seconds=180.0,
            ),
            TestCommand(
                VERIFIER_DURABILITY_FULL_SUITE_CHECK_ID,
                (python_executable, "-m", "pytest", "-q", "--tb=short", "--timeout=30"),
                timeout_seconds=120.0,
            ),
            TestCommand(
                VERIFIER_DURABILITY_PROPERTY_CHECK_ID,
                (python_executable, str(property_artifact)),
                timeout_seconds=60.0,
            ),
            TestCommand(
                VERIFIER_DURABILITY_MUTATION_CHECK_ID,
                (python_executable, str(mutation_artifact)),
                timeout_seconds=180.0,
            ),
        ),
        pyrefly_commands=(
            PyreflyCommand(
                VERIFIER_DURABILITY_STATIC_CHECK_ID,
                _STATIC_FILES,
                executable=pyrefly_executable,
                config_path="pyrefly.toml",
                timeout_seconds=60.0,
            ),
        ),
        property_check_ids=(VERIFIER_DURABILITY_PROPERTY_CHECK_ID,),
        mutation_check_ids=(VERIFIER_DURABILITY_MUTATION_CHECK_ID,),
        baseline_check_ids=(VERIFIER_DURABILITY_FULL_SUITE_CHECK_ID,),
        execution_metadata={
            "evaluator": "forward-verifier-durability-v1",
            "property_contract": "external",
            "mutation_contract": "targeted",
        },
    )


def _require_evaluator_artifact(evaluator_root: Path, relative_path: Path) -> Path:
    artifact = evaluator_root / relative_path
    if not artifact.is_file():
        raise ValueError(f"required evaluator artifact is missing: {artifact}")
    return artifact
