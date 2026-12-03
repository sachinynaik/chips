from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

import chips.evaluation.runtime as runtime
from chips.compiler.models import ContextBrief, RetrievedItems
from chips.compiler.builder import _retrieved_items_from_retrieval
from chips.compiler.verification import (
    VerificationCheck,
    VerificationCheckStatus,
    VerificationResult,
)
from chips.evaluation.candidates import candidate_from_commit, promote_candidate
from chips.evaluation.git_candidates import parse_git_log_candidates
from chips.evaluation.execution import (
    AgentExecution,
    CompilerInput,
    ExecutedTestEvidence,
    ReplayBuilderBinding,
    ReplayArmSession,
    VerificationEvidence,
    _observe_changed_paths,
    compile_with_builder,
    run_brief_replay,
    run_counterbalanced_replay,
    run_isolated_counterbalanced_replay,
    run_paired_replay,
)
from chips.evaluation.environment import replay_database_target
from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_baseline import ForwardBaseline
from chips.evaluation.runtime import (
    PreFixEvidence,
    ReplayRuntimeConfig,
    provision_forward_task_evidence,
    provision_pre_fix_evidence,
)
from chips.evaluation.replay import (
    AgentRun,
    HistoricalTask,
    RunComparison,
    build_corpus_manifest,
    compare_runs,
    evaluate_brief,
    load_corpus,
    load_corpus_manifest,
    load_registered_corpus,
    verify_corpus_manifest,
)


def _task() -> HistoricalTask:
    return HistoricalTask(
        task_id="issue-123",
        task_text="Prevent the reranker from losing relevant authentication context.",
        pre_fix_revision="base-sha",
        accepted_revision="fix-sha",
        expected_paths=(
            "src/chips/compiler/reranker.py",
            "tests/compiler/test_reranker.py",
        ),
        relevant_tests=("tests/compiler/test_reranker.py",),
        task_kind="bug",
        source_refs=("issue:123",),
    )


def _forward_task() -> ForwardTask:
    return ForwardTask(
        task_id="forward-file-signals-not-provided-v1",
        task_text="Distinguish missing file paths from unavailable file signals.",
        base_revision="forward-base-sha",
        acceptance_contract_artifact_id="contract:forward-file-signals-not-provided-v1",
        task_kind="feature",
        source_refs=("issue:forward-file-signals-not-provided-v1",),
    )


def _brief(*, files: list[str], tests: list[str]) -> ContextBrief:
    return ContextBrief(
        brief_id=uuid4(),
        task="Prevent the reranker from losing relevant authentication context.",
        scope="compiler",
        generated_at=datetime.now(UTC),
        latency_ms=42,
        task_kind="bug",
        retrieved=RetrievedItems(files=files, tests=tests),
        ranked_signals=[],
        hard_constraints=[],
        compressed_context="Use the reranker and its focused tests.",
    )


def _verification(status: VerificationCheckStatus) -> VerificationResult:
    return VerificationResult.from_checks(
        [
            VerificationCheck(
                check_id="replay-test",
                kind="test",
                status=status,
                source_artifact_ids=("test:replay",),
            )
        ]
    )


def _executed_test(path: str = "tests/compiler/test_reranker.py") -> ExecutedTestEvidence:
    return ExecutedTestEvidence(test_path=path, source_artifact_id="test:replay")


def test_changed_path_observer_includes_unstaged_staged_and_untracked_edits(tmp_path: Path) -> None:
    worktree = tmp_path / f"worktree-{uuid4().hex}"
    worktree.mkdir()

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-C", str(worktree), *args],
            check=True,
            capture_output=True,
            text=True,
        )

    git("init")
    (worktree / "unstaged.py").write_text("before\n", encoding="utf-8")
    (worktree / "staged.py").write_text("before\n", encoding="utf-8")
    git("add", "unstaged.py", "staged.py")
    git("-c", "user.name=CHIPS Test", "-c", "user.email=chips@example.invalid", "commit", "-m", "base")

    (worktree / "unstaged.py").write_text("after\n", encoding="utf-8")
    (worktree / "staged.py").write_text("after\n", encoding="utf-8")
    git("add", "staged.py")
    (worktree / "created.py").write_text("new\n", encoding="utf-8")

    assert _observe_changed_paths(worktree, "HEAD") == (
        "created.py",
        "staged.py",
        "unstaged.py",
    )


def test_evaluate_brief_measures_recall_against_accepted_fix_truth_only() -> None:
    result = evaluate_brief(
        _task(),
        _brief(
            files=["src/chips/compiler/reranker.py", "src/chips/compiler/builder.py"],
            tests=[],
        ),
    )

    assert result.file_recall == 0.5
    assert result.test_recall == 0.0
    assert result.retrieved_paths == ("src/chips/compiler/reranker.py",)
    assert result.retrieved_tests == ()
    assert result.brief_characters > 0


def test_historical_task_rejects_invalid_pre_fix_truth() -> None:
    with pytest.raises(ValueError, match="distinct"):
        HistoricalTask(
            task_id="issue-123",
            task_text="A task",
            pre_fix_revision="same-sha",
            accepted_revision="same-sha",
            expected_paths=("src/chips/compiler/reranker.py",),
        )

    with pytest.raises(ValueError, match="repository-relative POSIX"):
        HistoricalTask(
            task_id="issue-123",
            task_text="A task",
            pre_fix_revision="base-sha",
            accepted_revision="fix-sha",
            expected_paths=("C:\\chips\\reranker.py",),
        )


def test_load_corpus_keeps_accepted_patch_content_out_of_task_inputs(tmp_path) -> None:
    corpus = tmp_path / "historical_tasks.jsonl"
    corpus.write_text(
        json.dumps(
            {
                "task_id": "issue-123",
                "task_text": "A bug report",
                "pre_fix_revision": "base-sha",
                "accepted_revision": "fix-sha",
                "expected_paths": ["src/chips/compiler/reranker.py"],
                "relevant_tests": ["tests/compiler/test_reranker.py"],
                "accepted_patch": "must never be accepted as input",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="forbidden evaluation-truth fields"):
        load_corpus(corpus)


def test_corpus_manifest_is_order_independent_and_detects_task_drift() -> None:
    original = _task()
    second = replace(original, task_id="issue-124", task_text="Fix a different regression.")

    manifest = build_corpus_manifest((original, second))

    assert manifest.task_ids == ("issue-123", "issue-124")
    verify_corpus_manifest((second, original), manifest)

    with pytest.raises(ValueError, match="fingerprint"):
        verify_corpus_manifest(
            (replace(original, task_text="Mutated after registration."), second),
            manifest,
        )


def test_compare_runs_reports_deltas_without_using_agent_self_confidence() -> None:
    baseline = AgentRun(
        task_id="issue-123",
        arm="baseline",
        file_recall=0.5,
        test_recall=0.0,
        tool_calls=12,
        elapsed_seconds=300.0,
        verification_passed=False,
        completed=False,
    )
    chips = AgentRun(
        task_id="issue-123",
        arm="chips",
        file_recall=1.0,
        test_recall=1.0,
        tool_calls=7,
        elapsed_seconds=210.0,
        verification_passed=True,
        completed=True,
    )

    comparison = compare_runs(baseline, chips)

    assert comparison.file_recall_delta == 0.5
    assert comparison.test_recall_delta == 1.0
    assert comparison.tool_call_delta == -5
    assert comparison.elapsed_seconds_delta == -90.0
    assert comparison.verification_pass_delta == 1
    assert comparison.completion_delta == 1


def test_paired_replay_preserves_harness_telemetry_and_compares_available_metrics(tmp_path) -> None:
    executions = iter(
        [
            AgentExecution(
                tool_calls=12,
                elapsed_seconds=300.0,
                completed=False,
                input_tokens=1_000,
                output_tokens=400,
                cached_tokens=100,
                tool_errors=3,
                repair_loops=2,
            ),
            AgentExecution(
                tool_calls=7,
                elapsed_seconds=210.0,
                completed=True,
                input_tokens=800,
                output_tokens=350,
                cached_tokens=250,
                tool_errors=1,
                repair_loops=0,
            ),
        ]
    )

    result = run_paired_replay(
        _task(),
        repository=tmp_path / "repository",
        worktree_root=tmp_path / "worktrees",
        compiler=lambda task_input, worktree: _brief(files=[], tests=[]),
        agent=lambda agent_input: next(executions),
        verifier=lambda worktree: VerificationEvidence(verification=_verification("passed")),
        run_command=lambda command: None,
        observe_changed_paths=lambda worktree, base_revision: (),
    )

    assert result.baseline.input_tokens == 1_000
    assert result.chips.cached_tokens == 250
    assert result.chips.tool_errors == 1
    assert result.chips.repair_loops == 0
    assert result.comparison.input_tokens_delta == -200
    assert result.comparison.output_tokens_delta == -50
    assert result.comparison.cached_tokens_delta == 150
    assert result.comparison.tool_errors_delta == -2
    assert result.comparison.repair_loops_delta == -2


def test_compare_runs_leaves_unavailable_harness_telemetry_uncompared() -> None:
    baseline = AgentRun("issue-123", "baseline", 0.0, 0.0, 1, 1.0, False, False)
    chips = AgentRun(
        "issue-123",
        "chips",
        0.0,
        0.0,
        1,
        1.0,
        False,
        False,
        input_tokens=100,
        tool_errors=None,
    )

    comparison = compare_runs(baseline, chips)

    assert baseline.input_tokens is None
    assert chips.tool_errors is None
    assert comparison.input_tokens_delta is None
    assert comparison.output_tokens_delta is None
    assert comparison.cached_tokens_delta is None
    assert comparison.tool_errors_delta is None
    assert comparison.repair_loops_delta is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("input_tokens", -1),
        ("output_tokens", -1),
        ("cached_tokens", -1),
        ("tool_errors", -1),
        ("repair_loops", -1),
    ],
)
def test_agent_execution_rejects_negative_harness_telemetry(field: str, value: int) -> None:
    with pytest.raises(ValueError, match=field):
        AgentExecution(  # type: ignore[bad-argument-type]
            tool_calls=1, elapsed_seconds=1.0, completed=True, **{field: value}
        )


def test_agent_run_positional_construction_remains_backward_compatible() -> None:
    run = AgentRun("issue-123", "baseline", 0.0, 0.0, 1, 1.0, False, False)

    assert run.input_tokens is None
    assert run.output_tokens is None
    assert run.cached_tokens is None
    assert run.tool_errors is None
    assert run.repair_loops is None


def test_run_comparison_positional_construction_remains_backward_compatible() -> None:
    comparison = RunComparison("issue-123", 0.0, 0.0, 0, 0.0, 0, 0)

    assert comparison.input_tokens_delta is None
    assert comparison.output_tokens_delta is None
    assert comparison.cached_tokens_delta is None
    assert comparison.tool_errors_delta is None
    assert comparison.repair_loops_delta is None


@pytest.mark.parametrize("value", ["1", 1.5, True])
@pytest.mark.parametrize(
    "field",
    ["input_tokens", "output_tokens", "cached_tokens", "tool_errors", "repair_loops"],
)
def test_agent_execution_rejects_non_integer_harness_telemetry(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=field):
        AgentExecution(tool_calls=1, elapsed_seconds=1.0, completed=True, **{field: value})


@pytest.mark.parametrize("value", ["1", 1.5, True])
@pytest.mark.parametrize(
    "field",
    ["input_tokens", "output_tokens", "cached_tokens", "tool_errors", "repair_loops"],
)
def test_agent_run_rejects_non_integer_harness_telemetry(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=field):
        AgentRun(  # type: ignore[bad-argument-type]
            "issue-123", "baseline", 0.0, 0.0, 1, 1.0, False, False, **{field: value}
        )


def test_compare_runs_rejects_mismatched_tasks_or_arms() -> None:
    baseline = AgentRun("issue-123", "baseline", 0.0, 0.0, 1, 1.0, False, False)
    wrong_task = AgentRun("issue-999", "chips", 0.0, 0.0, 1, 1.0, False, False)
    wrong_arm = AgentRun("issue-123", "baseline", 0.0, 0.0, 1, 1.0, False, False)

    with pytest.raises(ValueError, match="same task"):
        compare_runs(baseline, wrong_task)
    with pytest.raises(ValueError, match="baseline/chips"):
        compare_runs(baseline, wrong_arm)


def test_candidate_extraction_keeps_real_fix_truth_held_out_until_promoted() -> None:
    candidate = candidate_from_commit(
        accepted_revision="fix-sha",
        parent_revision="base-sha",
        subject="fix(harvester): preserve file separators",
        changed_paths=(
            "src/chips/harvester/git_reader.py",
            "tests/harvester/test_git_reader.py",
        ),
    )

    assert candidate.status == "needs_task_source"
    assert candidate.relevant_tests == ("tests/harvester/test_git_reader.py",)
    assert candidate.task_text is None

    with pytest.raises(ValueError, match="pre-fix task source"):
        promote_candidate(candidate, task_text="", source_refs=())

    task = promote_candidate(
        candidate,
        task_text="Git log ingestion does not preserve file boundaries.",
        source_refs=("issue:456",),
    )
    assert task.pre_fix_revision == "base-sha"
    assert task.accepted_revision == "fix-sha"
    assert task.expected_paths == candidate.changed_paths


def test_parse_git_log_candidates_preserves_parent_and_changed_path_truth() -> None:
    raw_log = (
        "\x1dfix-sha\x1fbase-sha\x1ffix(harvester): retain file separators\n"
        "src/chips/harvester/git_reader.py\n"
        "tests/harvester/test_git_reader.py\n"
        "\x1demptied-sha\x1fprior-sha\x1fempty commit\n"
        "\x1dmerge-sha\x1fparent-a parent-b\x1fmerge branch\n"
        "src/chips/compiler/builder.py\n"
    )

    candidates = parse_git_log_candidates(raw_log)

    assert len(candidates) == 2
    assert candidates[0].accepted_revision == "fix-sha"
    assert candidates[0].parent_revision == "base-sha"
    assert candidates[0].relevant_tests == ("tests/harvester/test_git_reader.py",)
    assert candidates[1].parent_revision == "parent-a"


def test_chips_pilot_corpus_is_loadable_and_uses_frozen_pr_sources() -> None:
    repository_root = Path(__file__).parents[2]
    tasks = load_corpus(repository_root / "data" / "evaluation" / "chips_pilot_tasks.jsonl")

    assert [task.task_id for task in tasks] == ["github-pr:3", "github-pr:5", "github-pr:11"]
    assert all(task.source_refs[0].startswith("github-pr:") for task in tasks)
    assert tasks[-1].expected_paths == (
        "src/chips/harvester/daemon.py",
        "tests/harvester/test_daemon_unit.py",
    )


def test_chips_pilot_corpus_matches_its_committed_manifest() -> None:
    repository_root = Path(__file__).parents[2]
    tasks = load_registered_corpus(
        repository_root / "data" / "evaluation" / "chips_pilot_tasks.jsonl",
        repository_root / "data" / "evaluation" / "chips_pilot_manifest.json",
    )

    assert len(tasks) == 3


def test_register_replay_corpus_writes_manifest_and_refuses_overwrite(tmp_path) -> None:
    repository_root = Path(__file__).parents[2]
    corpus = repository_root / "data" / "evaluation" / "chips_pilot_tasks.jsonl"
    output = tmp_path / f"manifest-{uuid4().hex}.json"
    command = [
        sys.executable,
        str(repository_root / "scripts" / "register_replay_corpus.py"),
        str(corpus),
        str(output),
    ]

    first = subprocess.run(command, capture_output=True, text=True, check=False)

    assert first.returncode == 0, first.stderr
    verify_corpus_manifest(load_corpus(corpus), load_corpus_manifest(output))

    second = subprocess.run(command, capture_output=True, text=True, check=False)
    assert second.returncode != 0
    assert "already exists" in second.stderr


def test_run_brief_replay_compiles_only_pre_fix_input_in_isolated_worktree(tmp_path) -> None:
    commands: list[list[str]] = []
    received = []

    def run_command(command: list[str]) -> None:
        commands.append(command)

    def compiler(task_input, worktree: Path) -> ContextBrief:
        received.append((task_input, worktree))
        assert not hasattr(task_input, "accepted_revision")
        assert not hasattr(task_input, "expected_paths")
        return _brief(
            files=["src/chips/compiler/reranker.py", "tests/compiler/test_reranker.py"],
            tests=["tests/compiler/test_reranker.py"],
        )

    result = run_brief_replay(
        _task(),
        repository=tmp_path / "repository",
        worktree_root=tmp_path / "worktrees",
        compiler=compiler,
        run_command=run_command,
    )

    assert result.evaluation.file_recall == 1.0
    assert result.evaluation.test_recall == 1.0
    assert received[0][0].pre_fix_revision == "base-sha"
    assert received[0][1] == result.worktree
    assert commands[0][-1] == "base-sha"
    assert commands[1][3:6] == ["worktree", "remove", "--force"]


def test_compile_with_builder_requires_matching_pre_fix_evidence(tmp_path) -> None:
    builder = MagicMock()
    builder.build.return_value = _brief(files=[], tests=[])
    task_input = CompilerInput(
        task_id="issue-123",
        task_text="Fix the historical regression.",
        pre_fix_revision="base-sha",
        task_kind="bug",
        source_refs=(),
    )
    evidence = PreFixEvidence(
        task_id=task_input.task_id,
        pre_fix_revision=task_input.pre_fix_revision,
        target=replay_database_target(
            "postgresql://chips:secret@localhost:5432/chips_replay_issue_123",
            task_id=task_input.task_id,
        ),
        worktree=tmp_path,
        harvested_count=42,
    )
    builder_factory = MagicMock(return_value=ReplayBuilderBinding(builder=builder, evidence=evidence))
    compiler = compile_with_builder(builder_factory, evidence=evidence)

    result = compiler(task_input, tmp_path)

    assert result is builder.build.return_value
    builder_factory.assert_called_once_with(evidence)
    builder.build.assert_called_once_with(
        "Fix the historical regression.",
        repo_root=tmp_path,
        allow_live_probes=False,
    )

    with pytest.raises(ValueError, match="task-specific pre-fix evidence"):
        compiler(replace(task_input, task_id="issue-456"), tmp_path)
    compiler(task_input, tmp_path / "fresh-arm-worktree")
    assert builder.build.call_count == 2


def test_compile_with_builder_rejects_an_already_constructed_builder(tmp_path) -> None:
    task = _task()
    evidence = PreFixEvidence(
        task_id=task.task_id,
        pre_fix_revision=task.pre_fix_revision,
        target=replay_database_target(
            "postgresql://chips:secret@localhost:5432/chips_replay_issue_123",
            task_id=task.task_id,
        ),
        worktree=tmp_path,
        harvested_count=42,
    )

    with pytest.raises(TypeError, match="factory"):
        compile_with_builder(object(), evidence=evidence)


def test_compile_with_builder_rejects_a_factory_binding_for_different_evidence(tmp_path) -> None:
    task = _task()
    evidence = PreFixEvidence(
        task_id=task.task_id,
        pre_fix_revision=task.pre_fix_revision,
        target=replay_database_target(
            "postgresql://chips:secret@localhost:5432/chips_replay_issue_123",
            task_id=task.task_id,
        ),
        worktree=tmp_path,
        harvested_count=42,
    )
    other_evidence = replace(evidence, task_id="issue-456")
    compiler = compile_with_builder(
        lambda current: ReplayBuilderBinding(builder=MagicMock(), evidence=other_evidence),
        evidence=evidence,
    )

    with pytest.raises(ValueError, match="evidence binding"):
        compiler(
            CompilerInput(
                task_id=task.task_id,
                task_text=task.task_text,
                pre_fix_revision=task.pre_fix_revision,
                task_kind=task.task_kind,
                source_refs=task.source_refs,
            ),
            tmp_path,
        )


def test_run_brief_replay_removes_worktree_when_compiler_fails(tmp_path) -> None:
    commands: list[list[str]] = []

    def run_command(command: list[str]) -> None:
        commands.append(command)

    def failing_compiler(task_input, worktree: Path) -> ContextBrief:
        raise RuntimeError("compiler unavailable")

    with pytest.raises(RuntimeError, match="compiler unavailable"):
        run_brief_replay(
            _task(),
            repository=tmp_path / "repository",
            worktree_root=tmp_path / "worktrees",
            compiler=failing_compiler,
            run_command=run_command,
        )

    assert any(command[3:6] == ["worktree", "remove", "--force"] for command in commands)


def test_run_paired_replay_runs_same_task_in_separate_baseline_and_chips_worktrees(tmp_path) -> None:
    commands: list[list[str]] = []
    agent_inputs = []
    observed_paths = iter(
        [
            (),
            ("src/chips/compiler/reranker.py", "tests/compiler/test_reranker.py"),
        ]
    )

    def run_command(command: list[str]) -> None:
        commands.append(command)

    def compiler(task_input, worktree: Path) -> ContextBrief:
        return _brief(
            files=["src/chips/compiler/reranker.py", "tests/compiler/test_reranker.py"],
            tests=["tests/compiler/test_reranker.py"],
        )

    verifier_results = iter([_verification("failed"), _verification("passed")])

    def agent(agent_input) -> AgentExecution:
        agent_inputs.append(agent_input)
        if agent_input.brief is None:
            return AgentExecution(
                tool_calls=10,
                elapsed_seconds=100.0,
                completed=False,
            )
        return AgentExecution(
            tool_calls=4,
            elapsed_seconds=80.0,
            completed=True,
        )

    def verifier(worktree: Path) -> VerificationEvidence:
        return VerificationEvidence(
            verification=next(verifier_results),
            executed_tests=(_executed_test(),),
        )

    result = run_paired_replay(
        _task(),
        repository=tmp_path / "repository",
        worktree_root=tmp_path / "worktrees",
        compiler=compiler,
        agent=agent,
        verifier=verifier,
        run_command=run_command,
        observe_changed_paths=lambda worktree, base_revision: next(observed_paths),
    )

    assert [item.brief for item in agent_inputs] == [None, agent_inputs[1].brief]
    assert agent_inputs[0].task_text == agent_inputs[1].task_text
    assert result.comparison.file_recall_delta == 1.0
    assert result.comparison.tool_call_delta == -6
    assert result.comparison.verification_pass_delta == 1
    assert sum(command[3:6] == ["worktree", "add", "--detach"] for command in commands) == 2
    assert sum(command[3:6] == ["worktree", "remove", "--force"] for command in commands) == 2


def test_counterbalanced_replay_uses_fresh_runners_in_both_arm_orders(tmp_path) -> None:
    compiler_instances: list[object] = []
    agent_instances: list[object] = []
    verifier_instances: list[object] = []
    arm_order: list[str] = []

    def compiler_factory():
        compiler_instances.append(object())

        def compiler(task_input, worktree: Path) -> ContextBrief:
            return _brief(files=[], tests=[])

        return compiler

    def agent_factory():
        token = object()
        agent_instances.append(token)

        def agent(agent_input) -> AgentExecution:
            arm_order.append("chips" if agent_input.brief is not None else "baseline")
            return AgentExecution(tool_calls=1, elapsed_seconds=1.0, completed=True)

        return agent

    def verifier_factory():
        verifier_instances.append(object())

        def verifier(worktree: Path) -> VerificationEvidence:
            return VerificationEvidence(
                verification=_verification("passed"),
                executed_tests=(_executed_test(),),
            )

        return verifier

    result = run_counterbalanced_replay(
        _task(),
        repository=tmp_path / "repository",
        worktree_root=tmp_path / "worktrees",
        compiler_factory=compiler_factory,
        agent_factory=agent_factory,
        verifier_factory=verifier_factory,
        run_command=lambda command: None,
        observe_changed_paths=lambda worktree, base_revision: (),
    )

    assert arm_order == ["baseline", "chips", "chips", "baseline"]
    assert len(compiler_instances) == len({id(instance) for instance in compiler_instances}) == 4
    assert len(agent_instances) == len({id(instance) for instance in agent_instances}) == 4
    assert len(verifier_instances) == len({id(instance) for instance in verifier_instances}) == 4
    assert result.baseline_then_chips.arm_order == ("baseline", "chips")
    assert result.chips_then_baseline.arm_order == ("chips", "baseline")
    assert result.comparison.file_recall_delta == 0.0


def test_counterbalanced_replay_averages_observed_harness_telemetry(tmp_path) -> None:
    executions = iter(
        [
            AgentExecution(10, 10.0, True, 100, 40, 10, 4, 3),
            AgentExecution(8, 8.0, True, 80, 30, 20, 1, 1),
            AgentExecution(7, 7.0, True, 70, 25, 30, 0, 0),
            AgentExecution(9, 9.0, True, 90, 35, 15, 2, 2),
        ]
    )

    result = run_counterbalanced_replay(
        _task(),
        repository=tmp_path / "repository",
        worktree_root=tmp_path / "worktrees",
        compiler_factory=lambda: lambda task_input, worktree: _brief(files=[], tests=[]),
        agent_factory=lambda: lambda agent_input: next(executions),
        verifier_factory=lambda: lambda worktree: VerificationEvidence(
            verification=_verification("passed")
        ),
        run_command=lambda command: None,
        observe_changed_paths=lambda worktree, base_revision: (),
    )

    assert result.comparison.input_tokens_delta == -20.0
    assert result.comparison.output_tokens_delta == -10.0
    assert result.comparison.cached_tokens_delta == 12.5
    assert result.comparison.tool_errors_delta == -2.5
    assert result.comparison.repair_loops_delta == -2.0


def test_counterbalanced_replay_requires_telemetry_from_both_orders(tmp_path) -> None:
    executions = iter(
        [
            AgentExecution(10, 10.0, True, input_tokens=100, output_tokens=40),
            AgentExecution(8, 8.0, True, input_tokens=80, output_tokens=30),
            AgentExecution(7, 7.0, True, input_tokens=70, output_tokens=None),
            AgentExecution(9, 9.0, True, input_tokens=90, output_tokens=35),
        ]
    )

    result = run_counterbalanced_replay(
        _task(),
        repository=tmp_path / "repository",
        worktree_root=tmp_path / "worktrees",
        compiler_factory=lambda: lambda task_input, worktree: _brief(files=[], tests=[]),
        agent_factory=lambda: lambda agent_input: next(executions),
        verifier_factory=lambda: lambda worktree: VerificationEvidence(
            verification=_verification("passed")
        ),
        run_command=lambda command: None,
        observe_changed_paths=lambda worktree, base_revision: (),
    )

    assert result.comparison.input_tokens_delta == -20.0
    assert result.comparison.output_tokens_delta is None


def test_counterbalanced_replay_rejects_reused_compiler_agent_or_verifier_instances(tmp_path) -> None:
    def compiler_factory():
        def compiler(task_input, worktree: Path) -> ContextBrief:
            return _brief(files=[], tests=[])

        return compiler

    def shared_agent(agent_input) -> AgentExecution:
        return AgentExecution(tool_calls=1, elapsed_seconds=1.0, completed=True)

    def agent_factory():
        def agent(agent_input) -> AgentExecution:
            return AgentExecution(tool_calls=1, elapsed_seconds=1.0, completed=True)

        return agent

    def verifier_factory():
        def verifier(worktree: Path) -> VerificationEvidence:
            return VerificationEvidence(verification=_verification("passed"))

        return verifier

    shared_compiler = compiler_factory()

    with pytest.raises(ValueError, match="fresh compiler"):
        run_counterbalanced_replay(
            _task(),
            repository=tmp_path / "repository",
            worktree_root=tmp_path / "worktrees",
            compiler_factory=lambda: shared_compiler,
            agent_factory=agent_factory,
            verifier_factory=verifier_factory,
            run_command=lambda command: None,
            observe_changed_paths=lambda worktree, base_revision: (),
        )

    with pytest.raises(ValueError, match="fresh agent"):
        run_counterbalanced_replay(
            _task(),
            repository=tmp_path / "repository",
            worktree_root=tmp_path / "worktrees",
            compiler_factory=compiler_factory,
            agent_factory=lambda: shared_agent,
            verifier_factory=verifier_factory,
            run_command=lambda command: None,
            observe_changed_paths=lambda worktree, base_revision: (),
        )

    def shared_verifier(worktree: Path) -> VerificationEvidence:
        return VerificationEvidence(verification=_verification("passed"))

    with pytest.raises(ValueError, match="fresh verifier"):
        run_counterbalanced_replay(
            _task(),
            repository=tmp_path / "repository",
            worktree_root=tmp_path / "worktrees",
            compiler_factory=compiler_factory,
            agent_factory=agent_factory,
            verifier_factory=lambda: shared_verifier,
            run_command=lambda command: None,
            observe_changed_paths=lambda worktree, base_revision: (),
        )


def test_isolated_counterbalanced_replay_requires_unique_sessions_and_evidence_stores(tmp_path) -> None:
    task = _task()
    evidence = PreFixEvidence(
        task_id=task.task_id,
        pre_fix_revision=task.pre_fix_revision,
        target=replay_database_target(
            "postgresql://chips:secret@localhost:5432/chips_replay_issue_123",
            task_id=task.task_id,
        ),
        worktree=tmp_path / "harvest-worktree",
        harvested_count=42,
    )
    arm_order: list[str] = []
    closed: list[str] = []
    requests = []

    def session_factory(request):
        requests.append(request)
        index = len(requests)

        def compiler(task_input, worktree: Path) -> ContextBrief:
            return _brief(files=[], tests=[])

        def agent(agent_input) -> AgentExecution:
            arm_order.append("chips" if agent_input.brief is not None else "baseline")
            return AgentExecution(tool_calls=1, elapsed_seconds=1.0, completed=True)

        def verifier(worktree: Path) -> VerificationEvidence:
            return VerificationEvidence(verification=_verification("passed"))

        return ReplayArmSession(
            session_id=f"session-{index}",
            evidence_store_id=f"store-{index}",
            evidence=evidence,
            compiler=compiler,
            agent=agent,
            verifier=verifier,
            close=lambda: closed.append(f"session-{index}"),
        )

    result = run_isolated_counterbalanced_replay(
        task,
        repository=tmp_path / "repository",
        worktree_root=tmp_path / "worktrees",
        evidence=evidence,
        session_factory=session_factory,
        run_command=lambda command: None,
        observe_changed_paths=lambda worktree, base_revision: (),
        worktree_revision=lambda worktree: task.pre_fix_revision,
    )

    assert arm_order == ["baseline", "chips", "chips", "baseline"]
    assert [request.arm for request in requests] == ["baseline", "chips", "chips", "baseline"]
    assert all(request.evidence == evidence for request in requests)
    assert closed == ["session-1", "session-2", "session-3", "session-4"]
    assert result.comparison.verification_pass_delta == 0.0


def test_isolated_counterbalanced_replay_fails_closed_for_reused_evidence_store(tmp_path) -> None:
    task = _task()
    evidence = PreFixEvidence(
        task_id=task.task_id,
        pre_fix_revision=task.pre_fix_revision,
        target=replay_database_target(
            "postgresql://chips:secret@localhost:5432/chips_replay_issue_123",
            task_id=task.task_id,
        ),
        worktree=tmp_path / "harvest-worktree",
        harvested_count=42,
    )
    closed: list[str] = []
    counter = 0

    def session_factory(request):
        nonlocal counter
        counter += 1
        return ReplayArmSession(
            session_id=f"session-{counter}",
            evidence_store_id="shared-store",
            evidence=evidence,
            compiler=lambda task_input, worktree: _brief(files=[], tests=[]),
            agent=lambda agent_input: AgentExecution(1, 1.0, True),
            verifier=lambda worktree: VerificationEvidence(verification=_verification("passed")),
            close=lambda: closed.append(f"session-{counter}"),
        )

    with pytest.raises(ValueError, match="fresh evidence store"):
        run_isolated_counterbalanced_replay(
            task,
            repository=tmp_path / "repository",
            worktree_root=tmp_path / "worktrees",
            evidence=evidence,
            session_factory=session_factory,
            run_command=lambda command: None,
            observe_changed_paths=lambda worktree, base_revision: (),
            worktree_revision=lambda worktree: task.pre_fix_revision,
        )

    assert closed == ["session-1", "session-2"]


def test_isolated_counterbalanced_replay_rejects_non_prefixed_worktree_before_session_creation(
    tmp_path,
) -> None:
    task = _task()
    evidence = PreFixEvidence(
        task_id=task.task_id,
        pre_fix_revision=task.pre_fix_revision,
        target=replay_database_target(
            "postgresql://chips:secret@localhost:5432/chips_replay_issue_123",
            task_id=task.task_id,
        ),
        worktree=tmp_path / "harvest-worktree",
        harvested_count=42,
    )
    factory_called = False

    def session_factory(request):
        nonlocal factory_called
        factory_called = True
        raise AssertionError("session factory must not run")

    with pytest.raises(ValueError, match="pre-fix revision"):
        run_isolated_counterbalanced_replay(
            task,
            repository=tmp_path / "repository",
            worktree_root=tmp_path / "worktrees",
            evidence=evidence,
            session_factory=session_factory,
            run_command=lambda command: None,
            observe_changed_paths=lambda worktree, base_revision: (),
            worktree_revision=lambda worktree: "post-fix-sha",
        )

    assert factory_called is False


def test_paired_replay_uses_observed_worktree_paths_not_agent_claims(tmp_path) -> None:
    observed_paths = iter(
        [
            (),
            ("src/chips/compiler/reranker.py", "tests/compiler/test_reranker.py"),
        ]
    )

    def run_command(command: list[str]) -> None:
        return None

    def compiler(task_input, worktree: Path) -> ContextBrief:
        return _brief(files=[], tests=[])

    def agent(agent_input) -> AgentExecution:
        return AgentExecution(
            tool_calls=1,
            elapsed_seconds=1.0,
            completed=True,
        )

    def verifier(worktree: Path) -> VerificationEvidence:
        return VerificationEvidence(
            verification=_verification("passed"),
            executed_tests=(_executed_test(),),
        )

    result = run_paired_replay(
        _task(),
        repository=tmp_path / "repository",
        worktree_root=tmp_path / "worktrees",
        compiler=compiler,
        agent=agent,
        verifier=verifier,
        run_command=run_command,
        observe_changed_paths=lambda worktree, base_revision: next(observed_paths),
    )

    assert result.baseline.file_recall == 0.0
    assert result.chips.file_recall == 1.0


def test_paired_replay_observes_agent_changes_before_verification(tmp_path) -> None:
    events: list[str] = []
    observed_paths = iter([(), ("src/chips/compiler/reranker.py",)])

    def run_command(command: list[str]) -> None:
        return None

    def compiler(task_input, worktree: Path) -> ContextBrief:
        return _brief(files=[], tests=[])

    def agent(agent_input) -> AgentExecution:
        events.append("agent")
        return AgentExecution(tool_calls=1, elapsed_seconds=1.0, completed=True)

    def observe(worktree: Path, base_revision: str) -> tuple[str, ...]:
        events.append("observe")
        return next(observed_paths)

    def verifier(worktree: Path) -> VerificationEvidence:
        events.append("verifier")
        return VerificationEvidence(verification=_verification("passed"))

    run_paired_replay(
        _task(),
        repository=tmp_path / "repository",
        worktree_root=tmp_path / "worktrees",
        compiler=compiler,
        agent=agent,
        verifier=verifier,
        run_command=run_command,
        observe_changed_paths=observe,
    )

    assert events == ["agent", "observe", "verifier", "agent", "observe", "verifier"]


def test_agent_execution_rejects_changed_path_claims() -> None:
    with pytest.raises(TypeError, match="touched_paths"):
        AgentExecution(
            tool_calls=1,
            elapsed_seconds=1.0,
            completed=True,
            touched_paths=("src/agent_claim.py",),
        )


def test_verification_evidence_rejects_test_path_without_test_check_artifact() -> None:
    with pytest.raises(ValueError, match="test check artifact"):
        VerificationEvidence(
            verification=_verification("passed"),
            executed_tests=(
                ExecutedTestEvidence(
                    test_path="tests/compiler/test_reranker.py",
                    source_artifact_id="test:not-present",
                ),
            ),
        )


def test_replay_database_target_requires_a_task_scoped_disposable_postgres_database() -> None:
    target = replay_database_target(
        "postgresql://chips:secret@localhost:5432/chips_replay_github_pr_11",
        task_id="github-pr:11",
    )

    assert target.database_name == "chips_replay_github_pr_11"

    with pytest.raises(ValueError, match="disposable"):
        replay_database_target("postgresql://chips:secret@localhost:5432/chips", task_id="github-pr:11")
    with pytest.raises(ValueError, match="task-scoped"):
        replay_database_target(
            "postgresql://chips:secret@localhost:5432/chips_replay_other_task",
            task_id="github-pr:11",
        )
    with pytest.raises(ValueError, match="Postgres"):
        replay_database_target("sqlite:///tmp/chips_replay_github_pr_11", task_id="github-pr:11")


@pytest.mark.parametrize("existing_table", ["alembic_version", "cortex_memory"])
def test_default_freshness_checker_rejects_existing_chips_tables_and_disposes_engine(
    monkeypatch,
    existing_table: str,
) -> None:
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    connection.execute.return_value.scalar_one_or_none.return_value = existing_table
    monkeypatch.setattr(runtime, "create_engine", lambda database_url: engine)

    with pytest.raises(ValueError, match=existing_table):
        runtime._assert_database_is_fresh("postgresql://chips:secret@localhost:5432/chips_replay_issue_123")

    engine.connect.assert_called_once_with()
    connection.execute.assert_called_once()
    engine.dispose.assert_called_once_with()


def test_pre_fix_evidence_provisioner_migrates_then_fully_harvests_isolated_target(tmp_path) -> None:
    calls = []

    class FakeDaemon:
        def run_once(self, limit: int = 100) -> int:
            calls.append(("harvest", limit))
            return 42

    def migrate(database_url: str) -> None:
        calls.append(("migrate", database_url))

    def assert_fresh(database_url: str) -> None:
        calls.append(("fresh", database_url))

    def daemon_factory(**kwargs):
        calls.append(("daemon", kwargs))
        return FakeDaemon()

    result = provision_pre_fix_evidence(
        _task(),
        worktree=tmp_path / "pre-fix",
        config=ReplayRuntimeConfig(
            database_url="postgresql://chips:secret@localhost:5432/chips_replay_issue_123",
            ollama_base_url="http://localhost:11434",
            ollama_model="nomic-embed-code",
        ),
        assert_fresh=assert_fresh,
        migrate=migrate,
        daemon_factory=daemon_factory,
    )

    assert result.harvested_count == 42
    assert result.task_id == "issue-123"
    assert result.pre_fix_revision == "base-sha"
    assert calls[0][0] == "fresh"
    assert calls[1][0] == "migrate"
    assert calls[2][0] == "daemon"
    assert calls[2][1]["repo_path"] == str(tmp_path / "pre-fix")
    assert calls[3] == ("harvest", 100_000)


def test_pre_fix_evidence_provisioner_passes_explicit_embedding_environment(tmp_path) -> None:
    """Forward pilots must not rely on ambient Ollama-only embedding configuration."""
    received: dict[str, object] = {}

    class FakeDaemon:
        def run_once(self, limit: int = 100) -> int:
            return 1

    def daemon_factory(**kwargs):
        received.update(kwargs)
        return FakeDaemon()

    environment = {
        "CHIPS_EMBEDDING_PROVIDER": "e5",
        "CHIPS_E5_BASE_URL": "http://localhost:38002",
        "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
        "CHIPS_E5_VERSION": "1.0.0",
        "CHIPS_E5_DIMENSIONS": "768",
    }

    provision_pre_fix_evidence(
        _task(),
        worktree=tmp_path / "pre-fix",
        config=ReplayRuntimeConfig(
            database_url="postgresql://chips:secret@localhost:5432/chips_replay_issue_123",
            ollama_base_url="http://ignored-for-e5",
            ollama_model="ignored-for-e5",
            embedding_environment=environment,
        ),
        assert_fresh=lambda _: None,
        migrate=lambda _: None,
        daemon_factory=daemon_factory,
    )

    assert received["embedding_environment"] == environment
    assert received["ollama_base_url"] == "http://ignored-for-e5"
    assert received["ollama_model"] == "ignored-for-e5"


def test_forward_task_evidence_provisioner_harvests_exact_base_revision(tmp_path) -> None:
    calls: list[tuple[str, object]] = []

    class FakeDaemon:
        def run_once(self, limit: int = 100) -> int:
            calls.append(("harvest", limit))
            return 7

    def daemon_factory(**kwargs):
        calls.append(("daemon", kwargs))
        return FakeDaemon()

    result = provision_forward_task_evidence(
        _forward_task(),
        baseline=ForwardBaseline(
            task_id="forward-file-signals-not-provided-v1",
            repository=tmp_path / "source",
            base_revision="forward-base-sha",
            worktree=tmp_path / "forward-base",
        ),
        config=ReplayRuntimeConfig(
            database_url=(
                "postgresql://chips:secret@localhost:5432/"
                "chips_replay_forward_file_signals_not_provided_v1"
            ),
            repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
            tenant_id="evaluator",
        ),
        assert_fresh=lambda url: calls.append(("fresh", url)),
        migrate=lambda url: calls.append(("migrate", url)),
        daemon_factory=daemon_factory,
        resolve_worktree_revision=lambda worktree: "forward-base-sha",
    )

    assert result.task_id == "forward-file-signals-not-provided-v1"
    assert result.base_revision == "forward-base-sha"
    assert result.worktree == tmp_path / "forward-base"
    assert result.harvested_count == 7
    assert [kind for kind, _ in calls] == ["fresh", "migrate", "daemon", "harvest"]
    daemon_kwargs = calls[2][1]
    assert daemon_kwargs["repository_id"] == "81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa"
    assert daemon_kwargs["tenant_id"] == "evaluator"


def test_forward_task_evidence_provisioner_rejects_an_unscoped_corpus(tmp_path) -> None:
    with pytest.raises(ValueError, match="repository_id"):
        provision_forward_task_evidence(
            _forward_task(),
            baseline=ForwardBaseline(
                task_id="forward-file-signals-not-provided-v1",
                repository=tmp_path / "source",
                base_revision="forward-base-sha",
                worktree=tmp_path / "forward-base",
            ),
            config=ReplayRuntimeConfig(
                database_url=(
                    "postgresql://chips:secret@localhost:5432/"
                    "chips_replay_forward_file_signals_not_provided_v1_unscoped"
                )
            ),
            resolve_worktree_revision=lambda worktree: "forward-base-sha",
        )


def test_forward_task_evidence_provisioner_rejects_a_baseline_for_another_task(tmp_path) -> None:
    with pytest.raises(ValueError, match="validated forward baseline"):
        provision_forward_task_evidence(
            _forward_task(),
            baseline=ForwardBaseline(
                task_id="another-task",
                repository=tmp_path / "source",
                base_revision="forward-base-sha",
                worktree=tmp_path / "forward-base",
            ),
            config=ReplayRuntimeConfig(
                database_url="postgresql://chips:secret@localhost:5432/chips_replay_forward_mismatch"
            ),
        )


def test_forward_task_evidence_provisioner_rejects_a_baseline_with_the_wrong_checked_out_revision(
    tmp_path,
) -> None:
    with pytest.raises(ValueError, match="checked-out revision"):
        provision_forward_task_evidence(
            _forward_task(),
            baseline=ForwardBaseline(
                task_id="forward-file-signals-not-provided-v1",
                repository=tmp_path / "source",
                base_revision="forward-base-sha",
                worktree=tmp_path / "forward-base",
            ),
            config=ReplayRuntimeConfig(
                database_url="postgresql://chips:secret@localhost:5432/chips_replay_forward_mismatch"
            ),
            resolve_worktree_revision=lambda worktree: "different-sha",
        )


def test_pre_fix_evidence_provisioner_stops_before_migration_when_target_is_not_fresh(
    tmp_path,
) -> None:
    calls = []

    def assert_fresh(database_url: str) -> None:
        calls.append(("fresh", database_url))
        raise ValueError("already contains CHIPS history")

    def migrate(database_url: str) -> None:
        calls.append(("migrate", database_url))

    def daemon_factory(**kwargs):
        calls.append(("daemon", kwargs))
        raise AssertionError("must not create daemon")

    with pytest.raises(ValueError, match="already contains CHIPS history"):
        provision_pre_fix_evidence(
            _task(),
            worktree=tmp_path / "pre-fix",
            config=ReplayRuntimeConfig(
                database_url="postgresql://chips:secret@localhost:5432/chips_replay_issue_123",
                ollama_base_url="http://localhost:11434",
                ollama_model="nomic-embed-code",
            ),
            assert_fresh=assert_fresh,
            migrate=migrate,
            daemon_factory=daemon_factory,
        )

    assert calls == [("fresh", "postgresql://chips:secret@localhost:5432/chips_replay_issue_123")]


def test_retrieved_items_expose_only_actual_file_signal_paths() -> None:
    retrieved = _retrieved_items_from_retrieval(
        memories=[{"id": "memory-1"}],
        diffs=[{"sha": "diff-1"}],
        file_signals=[
            {"file_path": "src/chips/compiler/reranker.py"},
            {"file_path": "tests/compiler/test_reranker.py"},
        ],
    )

    assert retrieved.memories == [{"id": "memory-1"}]
    assert retrieved.diffs == [{"sha": "diff-1"}]
    assert retrieved.files == [
        "src/chips/compiler/reranker.py",
        "tests/compiler/test_reranker.py",
    ]
    assert retrieved.tests == []


def test_changed_path_observer_counts_files_the_agent_committed(tmp_path: Path) -> None:
    """E7: diff against the task's base revision, not HEAD, so a commit cannot hide edits."""
    worktree = tmp_path / f"worktree-{uuid4().hex}"
    worktree.mkdir()

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(worktree), *args], check=True, capture_output=True, text=True,
        ).stdout.strip()

    identity = ("-c", "user.name=CHIPS Test", "-c", "user.email=chips@example.invalid")
    git("init")
    (worktree / "kept.py").write_text("before\n", encoding="utf-8")
    (worktree / "committed.py").write_text("before\n", encoding="utf-8")
    git("add", ".")
    git(*identity, "commit", "-m", "base")
    base = git("rev-parse", "HEAD")

    (worktree / "committed.py").write_text("after\n", encoding="utf-8")
    git("add", "committed.py")
    git(*identity, "commit", "-m", "agent commit")
    (worktree / "created.py").write_text("new\n", encoding="utf-8")

    assert _observe_changed_paths(worktree, base) == ("committed.py", "created.py")


def test_git_log_candidate_read_is_bounded(monkeypatch) -> None:
    """E8: reading the candidate inventory cannot hang the evaluator."""
    from chips.evaluation import git_candidates

    seen: list[object] = []

    def fake_run(args, **kwargs):
        seen.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(git_candidates.subprocess, "run", fake_run)
    git_candidates.read_git_log_candidates(Path("."), limit=5)

    assert seen == [120]
