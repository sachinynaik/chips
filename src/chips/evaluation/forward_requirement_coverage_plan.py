"""Fixed evaluator-owned verification plan for requirement coverage v2."""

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


REQUIREMENT_COVERAGE_PROPERTY_CHECK_ID = "forward-requirement-coverage-property"
REQUIREMENT_COVERAGE_MUTATION_CHECK_ID = "forward-requirement-coverage-mutations"
REQUIREMENT_COVERAGE_STATIC_CHECK_ID = "forward-requirement-coverage-static"
REQUIREMENT_COVERAGE_REGRESSION_CHECK_ID = "forward-requirement-coverage-regression"
REQUIREMENT_COVERAGE_FULL_SUITE_CHECK_ID = "forward-requirement-coverage-full-suite"
REQUIREMENT_COVERAGE_TASK_ID = "forward-requirement-coverage-v2"
REQUIREMENT_COVERAGE_CONTRACT_ARTIFACT_ID = "contract:forward-requirement-coverage-v2"

_TASK_TEXT = (
    "Extend CHIPS briefs with explicit requirement-to-evidence coverage. Add an "
    "optional `requirements: list[str] | None` input to brief compilation and a "
    "`requirement_coverage` projection on ContextBrief. Each requirement must "
    "receive a stable requirement ID and a deterministic coverage result: "
    "`covered` with one or more lossless EvidenceBundle citation IDs, or "
    "`uncovered` with a concrete reason. Coverage must be derived only from the "
    "brief's lossless EvidenceBundle, never from compressed context or inferred "
    "prose. Persist it in ContextBrief snapshots and expose it through the MCP "
    "brief response without changing existing behavior when requirements are omitted."
)
_PROPERTY_ARTIFACT = Path("tests/evaluation/test_forward_requirement_coverage_v2_contract.py")
_MUTATION_ARTIFACT = Path("tests/evaluation/run_forward_requirement_coverage_v2_mutations.py")
_STATIC_FILES = ("src/chips/compiler", "src/chips/mcp")


def make_requirement_coverage_forward_task(base_revision: str) -> ForwardTask:
    """Build the immutable task declaration referenced by the evaluator contract."""

    return ForwardTask(
        task_id=REQUIREMENT_COVERAGE_TASK_ID,
        task_text=_TASK_TEXT,
        base_revision=base_revision,
        acceptance_contract_artifact_id=REQUIREMENT_COVERAGE_CONTRACT_ARTIFACT_ID,
        task_kind="feature",
        source_refs=(REQUIREMENT_COVERAGE_CONTRACT_ARTIFACT_ID,),
        requires_property_evidence=True,
        requires_mutation_evidence=True,
    )


def make_requirement_coverage_forward_verification_plan(
    *,
    evaluator_root: Path,
    tenant_id: str,
    python_executable: str = sys.executable,
    pyrefly_executable: str = "pyrefly",
) -> ForwardVerificationPlan:
    """Declare complete, evaluator-owned checks independently of either arm."""

    property_artifact = _require_evaluator_artifact(evaluator_root, _PROPERTY_ARTIFACT)
    mutation_artifact = _require_evaluator_artifact(evaluator_root, _MUTATION_ARTIFACT)
    return make_task_scoped_forward_verification_plan(
        tenant_id=tenant_id,
        test_commands=(
            TestCommand(
                REQUIREMENT_COVERAGE_REGRESSION_CHECK_ID,
                (
                    python_executable,
                    "-m",
                    "pytest",
                    "tests/compiler/test_builder.py",
                    "tests/mcp/modules/test_brief_module.py",
                    "tests/mcp/test_brief_tool.py",
                    "tests/unit/test_context_brief_snapshot.py",
                    "-q",
                ),
                timeout_seconds=180.0,
            ),
            TestCommand(
                REQUIREMENT_COVERAGE_FULL_SUITE_CHECK_ID,
                (python_executable, "-m", "pytest", "-q", "--tb=short", "--timeout=30"),
                timeout_seconds=120.0,
            ),
            TestCommand(
                REQUIREMENT_COVERAGE_PROPERTY_CHECK_ID,
                (python_executable, "-m", "pytest", str(property_artifact), "-q"),
                timeout_seconds=60.0,
            ),
            TestCommand(
                REQUIREMENT_COVERAGE_MUTATION_CHECK_ID,
                (python_executable, str(mutation_artifact)),
                timeout_seconds=180.0,
            ),
        ),
        pyrefly_commands=(
            PyreflyCommand(
                REQUIREMENT_COVERAGE_STATIC_CHECK_ID,
                _STATIC_FILES,
                executable=pyrefly_executable,
                config_path="pyrefly.toml",
                timeout_seconds=60.0,
            ),
        ),
        property_check_ids=(REQUIREMENT_COVERAGE_PROPERTY_CHECK_ID,),
        mutation_check_ids=(REQUIREMENT_COVERAGE_MUTATION_CHECK_ID,),
        baseline_check_ids=(
            REQUIREMENT_COVERAGE_REGRESSION_CHECK_ID,
            REQUIREMENT_COVERAGE_FULL_SUITE_CHECK_ID,
        ),
        execution_metadata={
            "evaluator": "forward-requirement-coverage-v2",
            "property_contract": "external",
            "mutation_contract": "targeted",
        },
    )


def _require_evaluator_artifact(evaluator_root: Path, relative_path: Path) -> Path:
    artifact = evaluator_root / relative_path
    if not artifact.is_file():
        raise ValueError(f"required evaluator artifact is missing: {artifact}")
    return artifact
