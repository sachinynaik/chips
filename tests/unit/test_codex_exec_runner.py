from __future__ import annotations

from datetime import UTC, datetime
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from chips.compiler.models import ContextBrief, EvidenceBundle, EvidenceItem, RetrievedItems
from chips.evaluation.codex_exec_runner import (
    CodexExecConfig,
    CodexProcessOutput,
    _run_codex_process,
    build_codex_prompt,
    create_codex_forward_arm_session,
    parse_codex_jsonl,
)
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_execution import ForwardAgentInput, ForwardArmRequest


def _task() -> ForwardTask:
    return ForwardTask(
        task_id="codex-runner-pilot",
        task_text="Add a deterministic forward-run adapter.",
        base_revision="base-sha",
        acceptance_contract_artifact_id="contract:codex-runner-pilot",
        task_kind="feature",
        source_refs=("issue:codex-runner-pilot",),
    )


def _brief() -> ContextBrief:
    brief_id = uuid4()
    return ContextBrief(
        brief_id=brief_id,
        task="Add a deterministic forward-run adapter.",
        scope="evaluation",
        generated_at=datetime.now(UTC),
        latency_ms=1,
        task_kind="feature",
        retrieved=RetrievedItems(),
        ranked_signals=[],
        hard_constraints=["MUST NOT: fabricate telemetry"],
        compressed_context="Use the existing forward evaluator.",
        evidence_bundle=EvidenceBundle(
            bundle_id=brief_id,
            evidence=[
                EvidenceItem(
                    evidence_id="mem:forward-evaluator",
                    kind="memory",
                    label="forward evaluator",
                    text="The evaluator owns verification.",
                    weight=0.9,
                )
            ],
        ),
    )


def test_build_codex_prompt_keeps_baseline_to_the_normal_task_only() -> None:
    task = _task()

    prompt = build_codex_prompt(ForwardAgentInput(task=task, worktree=Path("worktree"), brief=None))

    assert prompt.startswith(task.task_text)
    assert "<evaluation-environment>" in prompt
    assert "G2S2 fallback" in prompt
    assert "<chips-brief>" not in prompt


def test_live_sidecar_instruction_is_session_scoped(tmp_path: Path) -> None:
    task = _task()
    prompts: list[str] = []

    def run_process(command, prompt, cwd):
        prompts.append(prompt)
        return CodexProcessOutput(
            stdout='{"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":1,"cached_input_tokens":0}}',
            returncode=0,
        )

    request = ForwardArmRequest(task=task, arm="baseline", worktree=tmp_path, persisted_brief=None)
    session = create_codex_forward_arm_session(
        request,
        config=CodexExecConfig(prompt_suffix="\nUse the CHIPS MCP evidence tools."),
        verify=lambda path, changed: None,
        run_process=run_process,
    )
    session.run(ForwardAgentInput(task=task, worktree=tmp_path, brief=None))

    assert prompts == [build_codex_prompt(ForwardAgentInput(task, tmp_path, None)) + "\nUse the CHIPS MCP evidence tools."]


def test_build_codex_prompt_adds_a_delimited_agent_projection_only_to_treatment() -> None:
    task = _task()
    prompt = build_codex_prompt(ForwardAgentInput(task=task, worktree=Path("worktree"), brief=_brief()))

    assert prompt.startswith(task.task_text)
    assert "<chips-brief>" in prompt
    assert "</chips-brief>" in prompt
    assert "MUST NOT: fabricate telemetry" in prompt
    assert "mem:forward-evaluator" in prompt
    assert "The evaluator owns verification." in prompt
    assert "Use the existing forward evaluator." not in prompt
    assert "compressed_context" not in prompt
    assert "ranked_signals" not in prompt
    assert "<evaluation-environment>" in prompt


def test_parse_codex_jsonl_reports_observed_command_and_usage_metrics() -> None:
    execution = parse_codex_jsonl(
        '\n'.join(
            (
                '{"type":"item.completed","item":{"type":"command_execution","exit_code":0}}',
                '{"type":"item.completed","item":{"type":"command_execution","exit_code":1}}',
                '{"type":"turn.completed","usage":{"input_tokens":11,"output_tokens":7,"cached_input_tokens":3}}',
            )
        ),
        elapsed_seconds=2.5,
    )

    assert execution.completed is True
    assert execution.tool_calls == 2
    assert execution.tool_errors == 1
    assert execution.input_tokens == 11
    assert execution.output_tokens == 7
    assert execution.cached_tokens == 3
    assert execution.repair_loops is None


def test_parse_codex_jsonl_leaves_tool_metrics_unavailable_without_tool_events() -> None:
    execution = parse_codex_jsonl(
        '{"type":"turn.completed","usage":{"input_tokens":11}}',
        elapsed_seconds=2.5,
    )

    assert execution.completed is True
    assert execution.tool_calls is None
    assert execution.tool_errors is None


def test_parse_codex_jsonl_fails_closed_when_a_turn_does_not_complete() -> None:
    execution = parse_codex_jsonl('{"type":"turn.failed"}', elapsed_seconds=0.5)

    assert execution.completed is False
    assert execution.tool_calls is None
    assert execution.input_tokens is None


def test_parse_codex_jsonl_fails_closed_when_the_cli_exits_nonzero() -> None:
    execution = parse_codex_jsonl(
        '{"type":"turn.completed","usage":{"input_tokens":1}}',
        elapsed_seconds=0.5,
        returncode=1,
    )

    assert execution.completed is False
    assert execution.input_tokens == 1
    assert execution.tool_errors == 1


def test_factory_uses_a_fresh_ephemeral_json_session_and_preserves_worktree() -> None:
    task = _task()
    brief = _brief()
    calls: list[tuple[list[str], str, Path]] = []
    config = CodexExecConfig(command=("codex", "exec"), model="gpt-5-codex")

    def run_process(command: list[str], prompt: str, cwd: Path) -> CodexProcessOutput:
        calls.append((command, prompt, cwd))
        return CodexProcessOutput(
            stdout='{"type":"turn.completed","usage":{"input_tokens":5,"output_tokens":2}}',
            returncode=0,
        )

    session = create_codex_forward_arm_session(
        ForwardArmRequest(
            task=task,
            arm="baseline",
            worktree=Path("isolated-worktree"),
            persisted_brief=PersistedBrief(
                task=task,
                brief=brief,
                base_revision=task.base_revision,
                brief_artifact_id=f"brief:{brief.brief_id}",
            ),
        ),
        config=config,
        run_process=run_process,
        verify=lambda worktree, changed_paths: None,  # type: ignore[arg-type]
    )

    result = session.run(ForwardAgentInput(task=task, worktree=Path("isolated-worktree"), brief=None))

    assert result.completed is True
    assert len(calls) == 1
    command, prompt, cwd = calls[0]
    assert command == [
        "codex",
        "exec",
        "--json",
        "--ephemeral",
        "--sandbox",
        "workspace-write",
        "--model",
        "gpt-5-codex",
    ]
    assert prompt.startswith(task.task_text)
    assert "<evaluation-environment>" in prompt
    assert "<chips-brief>" not in prompt
    assert cwd == Path("isolated-worktree")
    assert session.session_id
    assert session.evidence_store_id


def test_factory_cites_a_lossless_trace_artifact_when_a_sink_is_configured() -> None:
    task = _task()
    request = ForwardArmRequest(task=task, arm="baseline", worktree=Path("worktree"), persisted_brief=None)
    captured: dict[str, object] = {}

    def capture_trace(request_, agent_input, process_output, prompt, execution) -> str:
        captured.update(
            request=request_,
            agent_input=agent_input,
            process_output=process_output,
            prompt=prompt,
            execution=execution,
        )
        return "forward-agent-trace:abc"

    session = create_codex_forward_arm_session(
        request,
        config=CodexExecConfig(command=("codex", "exec")),
        verify=lambda worktree, changed_paths: None,  # type: ignore[arg-type]
        run_process=lambda command, prompt, cwd: CodexProcessOutput(
            '{"type":"turn.completed","usage":{"input_tokens":5}}', 0
        ),
        capture_trace=capture_trace,
    )

    execution = session.run(ForwardAgentInput(task=task, worktree=Path("worktree"), brief=None))

    assert execution.trace_artifact_id == "forward-agent-trace:abc"
    assert captured["request"] is request
    assert str(captured["prompt"]).startswith(task.task_text)
    assert "<evaluation-environment>" in str(captured["prompt"])
    assert captured["process_output"] == CodexProcessOutput(
        '{"type":"turn.completed","usage":{"input_tokens":5}}', 0
    )


def test_factory_rejects_task_or_worktree_substitution() -> None:
    task = _task()
    brief = _brief()
    request = ForwardArmRequest(
        task=task,
        arm="baseline",
        worktree=Path("isolated-worktree"),
        persisted_brief=PersistedBrief(
            task=task,
            brief=brief,
            base_revision=task.base_revision,
            brief_artifact_id=f"brief:{brief.brief_id}",
        ),
    )
    session = create_codex_forward_arm_session(
        request,
        config=CodexExecConfig(),
        verify=lambda worktree, changed_paths: None,  # type: ignore[arg-type]
        run_process=lambda command, prompt, cwd: CodexProcessOutput("", 0),
    )

    with pytest.raises(ValueError, match="assigned forward arm"):
        session.run(ForwardAgentInput(task=task, worktree=Path("other-worktree"), brief=None))


class _FakePopen:
    """Records Popen arguments; communicate() follows a scripted list of outcomes."""

    instances: list["_FakePopen"] = []
    script: list[object] = []

    def __init__(self, args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.pid = 4321
        self.returncode = None
        self.killed = False
        _FakePopen.instances.append(self)

    def communicate(self, input=None, timeout=None):
        outcome = _FakePopen.script.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        self.returncode = 0 if self.returncode is None else self.returncode
        return outcome, ""

    def poll(self):
        return None if not self.killed else -9

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        self.waited = True
        return self.returncode


def _install_popen(monkeypatch, script):
    _FakePopen.instances = []
    _FakePopen.script = list(script)
    monkeypatch.setattr("chips.evaluation.codex_exec_runner.subprocess.Popen", _FakePopen)
    taskkills: list = []
    monkeypatch.setattr(
        "chips.evaluation.codex_exec_runner.subprocess.run",
        lambda args, **kwargs: taskkills.append(args) or SimpleNamespace(returncode=0),
    )
    return taskkills


def test_process_uses_platform_default_and_sets_live_g2s2_parent(monkeypatch) -> None:
    monkeypatch.delenv("G2S2_CLI_PID", raising=False)
    _install_popen(monkeypatch, ["out"])

    output = _run_codex_process([*CodexExecConfig().command, "--json"], "task", Path("repo"))

    process = _FakePopen.instances[0]
    expected = "codex.cmd" if os.name == "nt" else "codex"
    assert process.args[0] == expected
    assert process.kwargs["env"]["G2S2_CLI_PID"] == str(os.getpid())
    assert (output.stdout, output.returncode) == ("out", 0)


def test_process_records_a_timeout_as_an_incomplete_agent_run(monkeypatch) -> None:
    taskkills = _install_popen(
        monkeypatch, [subprocess.TimeoutExpired(["codex"], 12.0, output="partial output"), "partial output"],
    )

    output = _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=12.0)

    assert output.returncode == 124
    assert "timed out after 12.0 seconds" in output.stdout
    assert "partial output" in output.stdout
    if os.name == "nt":  # E6: the whole tree, not only the codex.cmd shim
        assert taskkills == [["taskkill.exe", "/F", "/T", "/PID", "4321"]]
    assert _FakePopen.instances[0].killed is True


def test_process_does_not_hang_when_a_grandchild_keeps_the_pipes_open(monkeypatch) -> None:
    _install_popen(
        monkeypatch,
        [subprocess.TimeoutExpired(["codex"], 5.0, output="early"),
         subprocess.TimeoutExpired(["codex"], 10.0)],
    )

    output = _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=5.0)

    assert output.returncode == 124
    assert "early" in output.stdout


def test_posix_timeout_kills_the_agent_process_group(monkeypatch) -> None:
    # S2-3: on POSIX, process.kill() reaches only the direct child; codex's
    # node grandchild would keep editing the arm worktree after the evaluator
    # moved on. The agent starts in its own session and the group is killed.
    _install_popen(
        monkeypatch,
        [subprocess.TimeoutExpired(["codex"], 5.0, output="early"), "early"],
    )
    monkeypatch.setattr("chips.evaluation.codex_exec_runner.sys.platform", "linux")
    killed_groups: list[tuple[int, int]] = []
    monkeypatch.setattr(
        "chips.evaluation.codex_exec_runner.os.killpg",
        lambda pgid, sig: killed_groups.append((pgid, sig)),
        raising=False,
    )

    output = _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=5.0)

    assert output.returncode == 124
    assert _FakePopen.instances[0].kwargs.get("start_new_session") is True
    assert killed_groups == [(4321, 9)]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")
def test_posix_timeout_leaves_no_grandchild_running(tmp_path) -> None:
    # A fresh folder per run: conftest's tmp_path is a fixed, uncleaned path,
    # so a marker left by one bad run would fail every later run (ci-engineer N1).
    work = tmp_path / uuid4().hex
    work.mkdir(parents=True)
    spawned = work / "grandchild-spawned"
    survived = work / "grandchild-survived"
    grandchild = (
        "import pathlib, time; "
        f"pathlib.Path({str(spawned)!r}).write_text('up'); time.sleep(5); "
        f"pathlib.Path({str(survived)!r}).write_text('alive')"
    )
    # The child waits until the grandchild exists before it idles, so the kill
    # cannot land before there is a grandchild to kill (ci-engineer N2).
    child = "\n".join(
        [
            "import pathlib, subprocess, sys, time",
            f"subprocess.Popen([sys.executable, '-c', {grandchild!r}])",
            "deadline = time.monotonic() + 10",
            f"while not pathlib.Path({str(spawned)!r}).exists() and time.monotonic() < deadline:",
            "    time.sleep(0.05)",
            "time.sleep(30)",
        ]
    )

    started = time.monotonic()
    output = _run_codex_process([sys.executable, "-c", child], "task", work, timeout_seconds=3.0)
    elapsed = time.monotonic() - started
    time.sleep(6)

    assert spawned.exists(), "the grandchild never started, so nothing was tested"
    assert output.returncode == 124
    assert elapsed < 8, "the final read waited on pipes a surviving grandchild held"
    assert not survived.exists(), "the grandchild outlived the timeout kill"


@pytest.mark.parametrize(
    "abort",
    [KeyboardInterrupt(), BrokenPipeError(32, "stdin closed"), OSError("read failed"), RuntimeError("boom")],
    ids=["interrupt", "broken_pipe", "os_error", "runtime_error"],
)
@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_an_abort_other_than_a_timeout_kills_the_agent_tree_and_reraises(monkeypatch, abort, platform) -> None:
    # T2: only TimeoutExpired killed the tree. Any other exception out of
    # communicate() (Ctrl-C, a broken stdin pipe, a read error) left the agent and
    # its grandchildren running and editing the arm worktree.
    taskkills = _install_popen(monkeypatch, [abort])
    monkeypatch.setattr("chips.evaluation.codex_exec_runner.sys.platform", platform)
    killed_groups: list[tuple[int, int]] = []
    monkeypatch.setattr(
        "chips.evaluation.codex_exec_runner.os.killpg",
        lambda pgid, sig: killed_groups.append((pgid, sig)),
        raising=False,
    )

    with pytest.raises(type(abort)):
        _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=5.0)

    if platform == "win32":
        assert taskkills == [["taskkill.exe", "/F", "/T", "/PID", "4321"]]
    else:
        assert killed_groups == [(4321, 9)]
    assert _FakePopen.instances[0].killed is True


def test_an_abort_after_the_agent_was_reaped_does_not_signal_a_reusable_pid(monkeypatch) -> None:
    # Once reaped, the pid (and the POSIX group id) may belong to another process.
    class _ReapedThenAbort(_FakePopen):
        def communicate(self, input=None, timeout=None):
            self.returncode = 0
            raise RuntimeError("failed after the agent exited")

    _FakePopen.instances = []
    monkeypatch.setattr("chips.evaluation.codex_exec_runner.subprocess.Popen", _ReapedThenAbort)
    taskkills: list = []
    monkeypatch.setattr(
        "chips.evaluation.codex_exec_runner.subprocess.run",
        lambda args, **kwargs: taskkills.append(args) or SimpleNamespace(returncode=0),
    )
    monkeypatch.setattr("chips.evaluation.codex_exec_runner.sys.platform", "linux")
    killed_groups: list = []
    monkeypatch.setattr(
        "chips.evaluation.codex_exec_runner.os.killpg",
        lambda pgid, sig: killed_groups.append((pgid, sig)),
        raising=False,
    )

    with pytest.raises(RuntimeError):
        _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=5.0)

    assert killed_groups == [] and taskkills == []


def test_an_abort_leaves_no_grandchild_running(tmp_path, monkeypatch) -> None:
    # Real processes on this OS: taskkill /T on Windows, the process group on POSIX.
    work = tmp_path / uuid4().hex
    work.mkdir(parents=True)
    spawned = work / "grandchild-spawned"
    survived = work / "grandchild-survived"
    grandchild = (
        "import pathlib, time; "
        f"pathlib.Path({str(spawned)!r}).write_text('up'); time.sleep(4); "
        f"pathlib.Path({str(survived)!r}).write_text('alive')"
    )
    child = "\n".join(
        [
            "import subprocess, sys, time",
            f"subprocess.Popen([sys.executable, '-c', {grandchild!r}])",
            "time.sleep(30)",
        ]
    )

    real_communicate = subprocess.Popen.communicate

    def abort_once_the_grandchild_runs(self, input=None, timeout=None):
        # Only the agent's own process aborts; taskkill's run() must work normally.
        if child not in self.args:
            return real_communicate(self, input, timeout)
        deadline = time.monotonic() + 10
        while not spawned.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        raise RuntimeError("evaluator aborted")

    monkeypatch.setattr(subprocess.Popen, "communicate", abort_once_the_grandchild_runs)
    with pytest.raises(RuntimeError, match="evaluator aborted"):
        _run_codex_process([sys.executable, "-c", child], "task", work, timeout_seconds=60.0)
    monkeypatch.undo()
    time.sleep(6)

    assert spawned.exists(), "the grandchild never started, so nothing was tested"
    assert not survived.exists(), "the grandchild outlived the abort"


@pytest.mark.parametrize("timeout_seconds", [0, -1])
def test_config_rejects_nonpositive_arm_timeout(timeout_seconds: float) -> None:
    with pytest.raises(ValueError, match="timeout_seconds"):
        CodexExecConfig(timeout_seconds=timeout_seconds)


def test_process_preserves_caller_g2s2_parent(monkeypatch) -> None:
    monkeypatch.setenv("G2S2_CLI_PID", "caller-owned")
    _install_popen(monkeypatch, [""])

    _run_codex_process(["codex", "exec"], "task", Path("repo"))

    assert _FakePopen.instances[0].kwargs["env"]["G2S2_CLI_PID"] == "caller-owned"

def test_a_failing_tree_kill_does_not_replace_the_abort(monkeypatch) -> None:
    # R7: the kill ran outside any try, so a taskkill timeout replaced the
    # KeyboardInterrupt the caller had to see.
    _install_popen(monkeypatch, [KeyboardInterrupt()])

    def kill_times_out(process):
        raise subprocess.TimeoutExpired(["taskkill.exe"], 10)

    monkeypatch.setattr("chips.evaluation.codex_exec_runner._kill_process_tree", kill_times_out)

    with pytest.raises(KeyboardInterrupt):
        _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=5.0)


def test_a_failed_kill_on_abort_is_logged_not_hidden(monkeypatch, caplog) -> None:
    # root-claude re-review nit: the R7 guard swallowed the kill error silently,
    # so a surviving agent tree left no trace.
    _install_popen(monkeypatch, [KeyboardInterrupt()])

    def kill_times_out(process):
        raise subprocess.TimeoutExpired(["taskkill.exe"], 10)

    monkeypatch.setattr("chips.evaluation.codex_exec_runner._kill_process_tree", kill_times_out)
    # A DB test earlier in the session runs migrations/env.py, whose fileConfig()
    # disables every logger that already exists, this one included.
    import logging

    monkeypatch.setattr(logging.getLogger("chips.evaluation.codex_exec_runner"), "disabled", False)

    with caplog.at_level("WARNING", logger="chips.evaluation.codex_exec_runner"):
        with pytest.raises(KeyboardInterrupt):
            _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=5.0)

    assert any("kill" in record.getMessage() for record in caplog.records)


def test_an_abort_reaps_the_killed_agent(monkeypatch) -> None:
    # R7: nothing waited for the killed child, leaving a zombie until GC.
    _install_popen(monkeypatch, [RuntimeError("boom")])
    monkeypatch.setattr("chips.evaluation.codex_exec_runner.sys.platform", "linux")
    monkeypatch.setattr(
        "chips.evaluation.codex_exec_runner.os.killpg", lambda pgid, sig: None, raising=False
    )

    with pytest.raises(RuntimeError, match="boom"):
        _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=5.0)

    assert getattr(_FakePopen.instances[0], "waited", False) is True


@pytest.mark.parametrize(
    "kill_error",
    [subprocess.TimeoutExpired(["taskkill.exe"], 10), OSError("taskkill missing")],
    ids=["taskkill_timeout", "os_error"],
)
def test_a_failing_tree_kill_does_not_replace_the_timeout_result(
    monkeypatch, caplog, kill_error
) -> None:
    # root-claude 2026-12-18: the timeout path called the tree kill unguarded, so a
    # failing taskkill escaped in place of the returncode-124 result.
    import logging

    _install_popen(
        monkeypatch,
        [subprocess.TimeoutExpired(["codex"], 5.0, output="early"),
         subprocess.TimeoutExpired(["codex"], 10.0)],
    )

    def kill_fails(process):
        raise kill_error

    monkeypatch.setattr("chips.evaluation.codex_exec_runner._kill_process_tree", kill_fails)
    monkeypatch.setattr(logging.getLogger("chips.evaluation.codex_exec_runner"), "disabled", False)

    with caplog.at_level("WARNING", logger="chips.evaluation.codex_exec_runner"):
        output = _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=5.0)

    assert output.returncode == 124
    assert "early" in output.stdout and "timed out after 5.0 seconds" in output.stdout
    # The direct child is killed even when the tree kill is not possible.
    assert _FakePopen.instances[0].killed is True
    assert any("could not kill" in record.getMessage() for record in caplog.records)


def test_a_failing_tree_kill_on_abort_still_kills_the_agent_itself(monkeypatch) -> None:
    _install_popen(monkeypatch, [KeyboardInterrupt()])

    def kill_fails(process):
        raise OSError("taskkill missing")

    monkeypatch.setattr("chips.evaluation.codex_exec_runner._kill_process_tree", kill_fails)

    with pytest.raises(KeyboardInterrupt):
        _run_codex_process(["codex", "exec"], "task", Path("repo"), timeout_seconds=5.0)

    assert _FakePopen.instances[0].killed is True
