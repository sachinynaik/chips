"""Codex CLI adapter for isolated forward-evaluation sessions."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from uuid import uuid4

from chips.compiler.agent_brief import context_brief_to_agent_projection
from chips.evaluation.agent_environment import (
    agent_environment,
    assert_codex_config_cannot_reach_chips,
)
from chips.evaluation.execution import AgentExecution
from chips.evaluation.forward import ForwardVerificationEvidence
from chips.evaluation.forward_execution import (
    ForwardAgentInput,
    ForwardArmRequest,
    ForwardArmSession,
)

_logger = logging.getLogger(__name__)


def _default_codex_command() -> tuple[str, ...]:
    """Use the Windows executable shim when subprocess resolves CLI commands."""
    return ("codex.cmd", "exec") if os.name == "nt" else ("codex", "exec")


@dataclass(frozen=True, slots=True)
class CodexExecConfig:
    """Stable, per-arm configuration for a noninteractive Codex session."""

    command: tuple[str, ...] = field(default_factory=_default_codex_command)
    model: str | None = None
    timeout_seconds: float = 600.0
    prompt_suffix: str = ""

    def __post_init__(self) -> None:
        if not self.command or any(not value for value in self.command):
            raise ValueError("codex command must not be empty")
        if self.model is not None and not self.model.strip():
            raise ValueError("codex model must not be blank")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


@dataclass(frozen=True, slots=True)
class CodexProcessOutput:
    """Raw process facts retained until the JSONL stream is interpreted."""

    stdout: str
    returncode: int


CodexProcessRunner = Callable[[list[str], str, Path], CodexProcessOutput]
ForwardVerifier = Callable[[Path, tuple[str, ...]], ForwardVerificationEvidence]
TraceCapture = Callable[
    [ForwardArmRequest, ForwardAgentInput, CodexProcessOutput, str, AgentExecution], str
]
_EVALUATION_ENVIRONMENT = """<evaluation-environment>
This is an unattended, isolated forward evaluation. The evaluator authorizes
the G2S2 fallback when Graphify or another optional search index is unavailable:
continue with the next available local search mechanism, record the limitation
in your final response, and do not build or modify index artifacts. Do not ask
for an interactive choice; implement and verify the assigned task.
</evaluation-environment>"""


def build_codex_prompt(agent_input: ForwardAgentInput) -> str:
    """Build the exact arm prompt without leaking treatment context to baseline."""
    if agent_input.brief is None:
        return f"{agent_input.task.task_text}\n\n{_EVALUATION_ENVIRONMENT}"

    projection = context_brief_to_agent_projection(agent_input.brief)
    rendered_brief = json.dumps(projection, sort_keys=True, separators=(",", ":"), default=str)
    return (
        f"{agent_input.task.task_text}\n\n{_EVALUATION_ENVIRONMENT}"
        f"\n\n<chips-brief>\n{rendered_brief}\n</chips-brief>"
    )


def _usage_value(usage: object, field_name: str) -> int | None:
    if not isinstance(usage, dict):
        return None
    value = usage.get(field_name)
    return value if isinstance(value, int) and value >= 0 else None


def parse_codex_jsonl(
    output: str,
    *,
    elapsed_seconds: float,
    returncode: int = 0,
) -> AgentExecution:
    """Convert Codex JSONL events into measured telemetry without inference."""
    tool_calls: int | None = None
    tool_errors: int | None = None
    completed_turn = False
    usage: object = None

    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue

        if event.get("type") == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") in {
                "command_execution",
                "function_call",
            "mcp_tool_call",
        }:
                tool_calls = (tool_calls or 0) + 1
                exit_code = item.get("exit_code")
                if isinstance(exit_code, int) and exit_code != 0:
                    tool_errors = (tool_errors or 0) + 1
        elif event.get("type") == "turn.completed":
            completed_turn = True
            usage = event.get("usage")

    return AgentExecution(
        tool_calls=tool_calls,
        elapsed_seconds=elapsed_seconds,
        completed=completed_turn and returncode == 0,
        input_tokens=_usage_value(usage, "input_tokens"),
        output_tokens=_usage_value(usage, "output_tokens"),
        cached_tokens=_usage_value(usage, "cached_input_tokens"),
        tool_errors=(tool_errors or 0) + 1 if returncode != 0 else tool_errors,
    )


def _run_codex_process(
    command: list[str], prompt: str, cwd: Path, *, timeout_seconds: float = 600.0
) -> CodexProcessOutput:
    """Run one agent turn, killing the whole process tree on expiry (E6).

    ``subprocess.run(timeout=...)`` kills only the direct child, which on
    Windows is the ``codex.cmd`` shim; the node process keeps the pipes open
    and the run blocks. The tree is killed instead, and the final read is
    itself bounded.
    """
    # E5: the agent never inherits CHIPS or evaluator database settings.
    environment = agent_environment()
    process = subprocess.Popen(
        [*command, "-"],
        cwd=cwd,
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        # S2-3: on POSIX the agent leads its own process group, so a timeout
        # can kill codex's node grandchild too, not only the direct child.
        start_new_session=sys.platform != "win32",
    )
    try:
        stdout, _stderr = process.communicate(prompt, timeout=timeout_seconds)
    except subprocess.TimeoutExpired as error:
        partial = _text(error.output)
        _kill_process_tree(process)
        try:
            stdout, _stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            # A process outside the killed tree still holds the pipes.
            stdout = partial
        return CodexProcessOutput(
            stdout=f"{stdout or partial}\n[evaluator] codex timed out after {timeout_seconds} seconds",
            returncode=124,
        )
    except BaseException:
        # T2: any other way out of communicate() (Ctrl-C, a broken stdin pipe, a
        # read error) must not leave the agent tree editing the arm worktree.
        # Only while unreaped: once reaped, the pid and POSIX group id may name
        # another process.
        if process.returncode is None:
            # R7: a kill that fails (a taskkill timeout) must not replace the
            # abort the caller has to see, and the killed child is reaped.
            try:
                _kill_process_tree(process)
            except Exception:
                _logger.warning("could not kill the agent process tree on abort", exc_info=True)
            try:
                process.wait(timeout=5)
            except Exception:
                _logger.warning("the killed agent was not reaped within 5 seconds", exc_info=True)
        raise
    return CodexProcessOutput(stdout=stdout, returncode=process.returncode)


def _text(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode(errors="replace")
    return value if isinstance(value, str) else ""


_SIGKILL = 9  # signal.SIGKILL; the signal module lacks it on Windows


def _kill_process_tree(process: subprocess.Popen[str]) -> None:
    if sys.platform == "win32":
        if process.poll() is None:
            subprocess.run(
                ["taskkill.exe", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
                check=False,
                timeout=10,
            )
    else:
        # The group outlives its leader, so kill it even if the child exited.
        # start_new_session made the child's pid the group id.
        try:
            # The group outlives its leader. Safe while the leader is unreaped:
            # a timed-out communicate() does not reap, so the pid (the group id)
            # cannot have been reused. Do not reap before this call.
            os.killpg(process.pid, _SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if process.poll() is None:
        process.kill()


def _command_for(config: CodexExecConfig) -> list[str]:
    command = [*config.command, "--json", "--ephemeral", "--sandbox", "workspace-write"]
    if config.model is not None:
        command.extend(("--model", config.model))
    return command


def create_codex_forward_arm_session(
    request: ForwardArmRequest,
    *,
    config: CodexExecConfig,
    verify: ForwardVerifier,
    run_process: CodexProcessRunner = _run_codex_process,
    capture_trace: TraceCapture | None = None,
    check_isolation: Callable[[], None] = assert_codex_config_cannot_reach_chips,
) -> ForwardArmSession:
    """Create one fresh process-backed session for an already-isolated worktree."""
    # E5: refuse an arm whose Codex config could reach CHIPS (both arms; the
    # treatment arm's brief is frozen in its prompt).
    check_isolation()
    session_id = f"codex:{uuid4()}"
    evidence_store_id = f"codex-jsonl:{uuid4()}"
    command = _command_for(config)

    def run(agent_input: ForwardAgentInput) -> AgentExecution:
        if agent_input.task != request.task or agent_input.worktree != request.worktree:
            raise ValueError("Codex session input must match its assigned forward arm")
        started = time.monotonic()
        prompt = build_codex_prompt(agent_input) + config.prompt_suffix
        if run_process is _run_codex_process:
            output = _run_codex_process(
                command, prompt, request.worktree, timeout_seconds=config.timeout_seconds
            )
        else:
            output = run_process(command, prompt, request.worktree)
        execution = parse_codex_jsonl(
            output.stdout,
            elapsed_seconds=time.monotonic() - started,
            returncode=output.returncode,
        )
        if capture_trace is None:
            return execution
        return replace(
            execution,
            trace_artifact_id=capture_trace(request, agent_input, output, prompt, execution),
        )

    return ForwardArmSession(
        session_id=session_id,
        evidence_store_id=evidence_store_id,
        run=run,
        verify=verify,
        close=lambda: None,
    )
