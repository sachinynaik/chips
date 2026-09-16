"""Fixed evaluator-owned verification plan for the file-signals forward pilot."""

from __future__ import annotations

from pathlib import Path
import sys

from chips.evaluation.forward_verifier import (
    ForwardVerificationPlan,
    make_task_scoped_forward_verification_plan,
)
from chips.evaluation.forward import ForwardTask
from chips.verifier.pyrefly_execution import PyreflyCommand
from chips.verifier.test_execution import TestCommand


FILE_SIGNALS_PROPERTY_CHECK_ID = "forward-file-signals-property"
FILE_SIGNALS_MUTATION_CHECK_ID = "forward-file-signals-mutations"
FILE_SIGNALS_STATIC_CHECK_ID = "forward-file-signals-static"
FILE_SIGNALS_REGRESSION_CHECK_ID = "forward-file-signals-regression"
FILE_SIGNALS_FULL_SUITE_CHECK_ID = "forward-file-signals-full-suite"
FILE_SIGNALS_TASK_ID = "forward-file-signals-not-provided-v1"
FILE_SIGNALS_CONTRACT_ARTIFACT_ID = "contract:forward-file-signals-not-provided-v1"
_TASK_TEXT = (
    "Distinguish a caller not supplying file paths from CHIPS file-signal "
    "infrastructure being unavailable. A brief built without caller paths and "
    "without inferred candidates must report file_signals as not_provided, not "
    "not_configured. Preserve existing meaning of not_configured for "
    "infrastructure configuration and governor short-circuit cases. Keep the "
    "public brief/MCP contract deterministic and backward-compatible."
)

_PROPERTY_ARTIFACT = Path("tests/evaluation/test_forward_file_signals_contract.py")
_MUTATION_ARTIFACT = Path("tests/evaluation/run_forward_file_signals_mutations.py")
_STATIC_FILES = (
    "src/chips/compiler",
    "src/chips/mcp",
)


def make_file_signals_forward_task(base_revision: str) -> ForwardTask:
    """Build the immutable task declaration referenced by the evaluator contract."""
    return ForwardTask(
        task_id=FILE_SIGNALS_TASK_ID,
        task_text=_TASK_TEXT,
        base_revision=base_revision,
        acceptance_contract_artifact_id=FILE_SIGNALS_CONTRACT_ARTIFACT_ID,
        task_kind="feature",
        source_refs=(FILE_SIGNALS_CONTRACT_ARTIFACT_ID,),
        requires_property_evidence=True,
        requires_mutation_evidence=True,
    )


def make_file_signal_forward_verification_plan(
    *,
    evaluator_root: Path,
    tenant_id: str,
    python_executable: str = sys.executable,
    pyrefly_executable: str = "pyrefly",
) -> ForwardVerificationPlan:
    """Declare the complete evaluator plan independently of either agent arm.

    The contract and mutation scripts deliberately reside under the evaluator
    root, while execution is rebound to each arm worktree by
    ``execute_forward_verification``.
    """
    property_artifact = _require_evaluator_artifact(evaluator_root, _PROPERTY_ARTIFACT)
    mutation_artifact = _require_evaluator_artifact(evaluator_root, _MUTATION_ARTIFACT)
    return make_task_scoped_forward_verification_plan(
        tenant_id=tenant_id,
        test_commands=(
            TestCommand(
                FILE_SIGNALS_REGRESSION_CHECK_ID,
                (
                    python_executable,
                    "-m",
                    "pytest",
                    "tests/compiler",
                    "tests/mcp",
                    "tests/unit/test_context_brief_snapshot.py",
                    "-q",
                ),
                timeout_seconds=180.0,
            ),
            TestCommand(
                FILE_SIGNALS_FULL_SUITE_CHECK_ID,
                (python_executable, "-m", "pytest", "-q", "--tb=short", "--timeout=30"),
                timeout_seconds=120.0,
            ),
            TestCommand(
                FILE_SIGNALS_PROPERTY_CHECK_ID,
                (python_executable, str(property_artifact)),
                timeout_seconds=60.0,
            ),
            TestCommand(
                FILE_SIGNALS_MUTATION_CHECK_ID,
                (python_executable, str(mutation_artifact)),
                timeout_seconds=180.0,
            ),
        ),
        pyrefly_commands=(
            PyreflyCommand(
                FILE_SIGNALS_STATIC_CHECK_ID,
                _STATIC_FILES,
                executable=pyrefly_executable,
                config_path="pyrefly.toml",
                timeout_seconds=60.0,
            ),
        ),
        property_check_ids=(FILE_SIGNALS_PROPERTY_CHECK_ID,),
        mutation_check_ids=(FILE_SIGNALS_MUTATION_CHECK_ID,),
        execution_metadata={
            "evaluator": "forward-file-signals-v1",
            "property_contract": "external",
            "mutation_contract": "targeted",
        },
    )


def _require_evaluator_artifact(evaluator_root: Path, relative_path: Path) -> Path:
    artifact = evaluator_root / relative_path
    if not artifact.is_file():
        raise ValueError(f"evaluator artifact is missing: {artifact}")
    return artifact
