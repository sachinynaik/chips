from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from chips.compiler.verification import VerificationCheck, VerificationResult
from chips.evaluation.forward_verifier import (
    ForwardVerificationPlan,
    execute_forward_baseline_preflight,
    execute_forward_verification,
    make_task_scoped_forward_verification_plan,
)
from chips.evaluation.forward_file_signals_runner import (
    make_evaluator_verification_environment,
)
from chips.verifier.orchestrator import VerificationExecutionPlan
from chips.verifier.pyrefly_execution import PyreflyCommand
from chips.verifier.test_execution import TestCommand as _TestCommand


class _ArtifactWriter:
    def __init__(self) -> None:
        self.captures: list[tuple[str, str, str, dict[str, object]]] = []

    def capture(
        self,
        tenant_id: str,
        artifact_id: str,
        source_kind: str,
        payload: dict[str, object],
    ) -> bool:
        self.captures.append((tenant_id, artifact_id, source_kind, payload))
        return True


def _plan(**overrides: object) -> ForwardVerificationPlan:
    values: dict[str, object] = {
        "execution_plan": VerificationExecutionPlan(
            tenant_id="tenant-forward",
            test_commands=(
                _TestCommand("unit", ("pytest", "tests/unit")),
                _TestCommand("property", ("pytest", "tests/property")),
                _TestCommand("mutation", ("pytest", "tests/mutation")),
            ),
        ),
        "property_check_ids": ("property",),
        "mutation_check_ids": ("mutation",),
    }
    values.update(overrides)
    return ForwardVerificationPlan(**values)  # type: ignore[arg-type]


def _accepted_result() -> VerificationResult:
    return VerificationResult.from_checks(
        [
            VerificationCheck("unit", "test", "passed", ("test:unit",)),
            VerificationCheck("property", "test", "passed", ("test:property",)),
            VerificationCheck("mutation", "test", "passed", ("test:mutation",)),
        ]
    )


def test_plan_rejects_duplicate_or_undeclared_property_and_mutation_checks() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        _plan(property_check_ids=("property",), mutation_check_ids=("property",))
    with pytest.raises(ValueError, match="declared test command"):
        _plan(property_check_ids=("missing",))


def test_task_scoped_plan_requires_explicit_check_scopes() -> None:
    plan = make_task_scoped_forward_verification_plan(
        tenant_id="tenant-forward",
        test_commands=(
            _TestCommand("regression", ("pytest", "tests/verifier")),
            _TestCommand("property", ("python", "contract.py")),
            _TestCommand("mutation", ("python", "mutations.py")),
        ),
        pyrefly_commands=(PyreflyCommand("static", ("src/chips/verifier",)),),
        property_check_ids=("property",),
        mutation_check_ids=("mutation",),
        execution_metadata={"evaluator": "forward-verifier-v1"},
    )

    assert tuple(command.check_id for command in plan.execution_plan.test_commands) == (
        "regression",
        "property",
        "mutation",
    )
    assert plan.execution_plan.pyrefly_commands[0].files == ("src/chips/verifier",)
    assert plan.execution_plan.execution_metadata == {"evaluator": "forward-verifier-v1"}


def test_execution_captures_canonical_changed_paths_and_binds_commands_to_worktree() -> None:
    writer = _ArtifactWriter()
    worktree = Path("isolated-worktree")
    run_calls: list[tuple[tuple[str, ...], object]] = []
    verification_plan = _plan()

    def run_process(command: tuple[str, ...], **kwargs: object) -> SimpleNamespace:
        run_calls.append((command, kwargs.get("cwd")))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def execute_plan(plan: VerificationExecutionPlan, *, artifact_writer, runner, pyrefly_runner):
        assert plan is verification_plan.execution_plan
        assert pyrefly_runner is runner
        runner(("pytest", "tests/unit"), capture_output=True, check=False, text=True, timeout=1)
        return _accepted_result()

    evidence = execute_forward_verification(
        verification_plan,
        worktree=worktree,
        changed_paths=("src/chips/example.py", "tests/test_example.py"),
        artifact_writer=writer,
        run_process=run_process,
        execute_plan=execute_plan,
    )

    assert evidence.is_accepted_for(
        SimpleNamespace(requires_property_evidence=True, requires_mutation_evidence=True)
    )
    assert evidence.property_test_artifact_ids == ("test:property",)
    assert evidence.mutation_test_artifact_ids == ("test:mutation",)
    assert run_calls == [(("pytest", "tests/unit"), worktree)]
    assert writer.captures == [
        (
            "tenant-forward",
            evidence.changed_path_artifact_id,
            "forward_changed_paths",
            {"changed_paths": ["src/chips/example.py", "tests/test_example.py"]},
        )
    ]
    assert evidence.changed_path_artifact_id.startswith("forward-changed-paths:")


def test_execution_fails_closed_when_a_declared_property_check_has_no_cited_artifact() -> None:
    writer = _ArtifactWriter()

    result = VerificationResult.from_checks([VerificationCheck("unit", "test", "passed", ("test:unit",))])

    with pytest.raises(ValueError, match="cited artifact"):
        execute_forward_verification(
            _plan(mutation_check_ids=()),
            worktree=Path("isolated-worktree"),
            changed_paths=(),
            artifact_writer=writer,
            execute_plan=lambda plan, **kwargs: result,
        )


@pytest.mark.parametrize("paths", [("../outside.py",), ("src\\windows.py",), ("",)])
def test_execution_rejects_unsafe_changed_path_artifacts(paths: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="repository-relative POSIX"):
        execute_forward_verification(
            _plan(),
            worktree=Path("isolated-worktree"),
            changed_paths=paths,
            artifact_writer=_ArtifactWriter(),
            execute_plan=lambda **kwargs: _accepted_result(),
        )


def test_execution_rejects_a_scalar_changed_path_or_duplicate_paths() -> None:
    for paths in ("a", ("src/chips/example.py", "src/chips/example.py")):
        with pytest.raises(ValueError, match="changed paths"):
            execute_forward_verification(
                _plan(),
                worktree=Path("isolated-worktree"),
                changed_paths=paths,  # type: ignore[arg-type]
                artifact_writer=_ArtifactWriter(),
                execute_plan=lambda plan, **kwargs: _accepted_result(),
            )


@pytest.mark.parametrize(
    "runner_kwargs",
    [{"shell": True}, {"cwd": Path("other-worktree")}],
)
def test_execution_rejects_shell_or_cwd_overrides_from_verifier_adapters(
    runner_kwargs: dict[str, object],
) -> None:
    def execute_plan(plan, *, artifact_writer, runner, pyrefly_runner):
        runner(("pytest", "tests/unit"), **runner_kwargs)
        return _accepted_result()

    with pytest.raises(ValueError, match="forward verifier command"):
        execute_forward_verification(
            _plan(),
            worktree=Path("isolated-worktree"),
            changed_paths=(),
            artifact_writer=_ArtifactWriter(),
            execute_plan=execute_plan,
        )


def test_execution_binds_pythonpath_to_the_verified_worktree_source() -> None:
    writer = _ArtifactWriter()
    captured_environment: dict[str, str] = {}
    worktree = Path("frozen-worktree")

    def run_process(command, **kwargs):
        captured_environment.update(kwargs["env"])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    execute_forward_verification(
        _plan(),
        worktree=worktree,
        changed_paths=(),
        artifact_writer=writer,
        run_process=run_process,
        execute_plan=lambda plan, *, artifact_writer, runner, pyrefly_runner: (
            runner(("pytest", "tests/unit"), capture_output=True, check=False, text=True, timeout=1),
            _accepted_result(),
        )[1],
    )

    assert captured_environment["PYTHONPATH"].split(";")[0] == str(worktree / "src")


def test_execution_discards_injected_evaluator_pythonpath() -> None:
    writer = _ArtifactWriter()
    captured_environment: dict[str, str] = {}

    def run_process(command, **kwargs):
        captured_environment.update(kwargs["env"])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    execute_forward_verification(
        _plan(),
        worktree=Path("frozen-worktree"),
        changed_paths=(),
        artifact_writer=writer,
        run_process=run_process,
        execute_plan=lambda plan, *, artifact_writer, runner, pyrefly_runner: (
            runner(
                ("pytest", "tests/unit"),
                capture_output=True,
                check=False,
                env={"PYTHONPATH": "C:/evaluator/src"},
                text=True,
                timeout=1,
            ),
            _accepted_result(),
        )[1],
    )

    assert captured_environment["PYTHONPATH"] == str(Path("frozen-worktree") / "src")


def test_execution_exposes_evaluator_database_only_to_property_and_mutation_checks() -> None:
    writer = _ArtifactWriter()
    environments: dict[str, dict[str, str]] = {}

    def run_process(command, **kwargs):
        environments[command[-1]] = kwargs["env"]
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def execute_plan(plan, *, artifact_writer, runner, pyrefly_runner):
        checks = []
        for command in plan.test_commands:
            runner(command.command, capture_output=True, check=False, text=True, timeout=1)
            checks.append(
                VerificationCheck(command.check_id, "test", "passed", (f"test:{command.check_id}",))
            )
        return VerificationResult.from_checks(checks, execution_metadata=plan.execution_metadata)

    execute_forward_verification(
        _plan(),
        worktree=Path("isolated-worktree"),
        changed_paths=(),
        artifact_writer=writer,
        environment={
            "CHIPS_DB_URL": "postgresql://evaluator/db",
            "CHIPS_TEST_DB_ROOT_URL": "postgresql://evaluator/postgres",
            "CHIPS_EVALUATOR_RUN": "1",
        },
        run_process=run_process,
        execute_plan=execute_plan,
    )

    assert "CHIPS_DB_URL" not in environments["tests/unit"]
    assert "CHIPS_TEST_DB_ROOT_URL" not in environments["tests/unit"]
    assert "CHIPS_EVALUATOR_RUN" not in environments["tests/unit"]
    for command in ("tests/property", "tests/mutation"):
        assert environments[command]["CHIPS_DB_URL"] == "postgresql://evaluator/db"
        assert environments[command]["CHIPS_EVALUATOR_RUN"] == "1"


def test_baseline_preflight_excludes_expected_task_property_and_mutation_failures() -> None:
    writer = _ArtifactWriter()
    seen: list[VerificationExecutionPlan] = []

    result = execute_forward_baseline_preflight(
        _plan(),
        worktree=Path("frozen-baseline"),
        artifact_writer=writer,
        execute_plan=lambda plan, **kwargs: (
            seen.append(plan),
            VerificationResult.from_checks([VerificationCheck("unit", "test", "passed", ("test:unit",))]),
        )[1],
    )

    assert result.outcome == "accepted"
    assert [command.check_id for command in seen[0].test_commands] == ["unit"]


def test_baseline_preflight_strips_evaluator_database_environment() -> None:
    captured_environment: dict[str, str] = {}

    def run_process(command, **kwargs):
        captured_environment.update(kwargs["env"])
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def execute_plan(plan, *, artifact_writer, runner, pyrefly_runner):
        runner(("pytest", "tests/unit"), capture_output=True, check=False, text=True, timeout=1)
        return VerificationResult.from_checks([VerificationCheck("unit", "test", "passed", ("test:unit",))])

    execute_forward_baseline_preflight(
        _plan(),
        worktree=Path("frozen-baseline"),
        artifact_writer=_ArtifactWriter(),
        environment={
            "CHIPS_DB_URL": "postgresql://evaluator/db",
            "CHIPS_TEST_DB_ROOT_URL": "postgresql://evaluator/postgres",
            "CHIPS_EVALUATOR_RUN": "1",
        },
        run_process=run_process,
        execute_plan=execute_plan,
    )

    assert "CHIPS_DB_URL" not in captured_environment
    assert "CHIPS_TEST_DB_ROOT_URL" not in captured_environment
    assert "CHIPS_EVALUATOR_RUN" not in captured_environment


def test_baseline_preflight_rejects_a_plan_without_a_baseline_check() -> None:
    plan = _plan(
        execution_plan=VerificationExecutionPlan(
            tenant_id="tenant-forward",
            test_commands=(
                _TestCommand("property", ("pytest", "tests/property")),
                _TestCommand("mutation", ("pytest", "tests/mutation")),
            ),
        ),
    )

    with pytest.raises(ValueError, match="at least one ordinary check"):
        execute_forward_baseline_preflight(
            plan,
            worktree=Path("frozen-baseline"),
            artifact_writer=_ArtifactWriter(),
        )


def test_evaluator_verification_environment_enables_external_contracts() -> None:
    environment = make_evaluator_verification_environment(
        database_url="postgresql://postgres:postgres@127.0.0.1:5498/chips_eval"
    )

    assert environment == {
        "CHIPS_DB_URL": "postgresql://postgres:postgres@127.0.0.1:5498/chips_eval",
        "CHIPS_TEST_DB_ROOT_URL": "postgresql://postgres:postgres@127.0.0.1:5498/postgres",
        "CHIPS_EVALUATOR_RUN": "1",
    }
