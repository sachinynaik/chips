"""Bounded Codex sessions that stop a forward screen on invalid arm evidence."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from chips.evaluation.codex_exec_runner import (
    CodexExecConfig,
    CodexProcessOutput,
    _run_codex_process,
    create_codex_forward_arm_session,
)
from chips.evaluation.forward_execution import (
    ForwardAgentInput,
    ForwardArmRequest,
    ForwardArmSession,
)
from chips.evaluation.forward_launch import make_evaluator_session_factory


class ForwardPilotEarlyStop(RuntimeError):
    """An arm cannot support a valid accepted-completion comparison."""

    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload
        super().__init__(f"forward pilot stopped after {payload['arm']}: {payload['reason']}")


def run_bounded_process(
    command: list[str], prompt: str, cwd: Path, *, timeout_seconds: float
) -> CodexProcessOutput:
    """Enforce an arm cap and kill the whole process tree on expiry.

    One implementation for both runners (E6): the shared Codex runner owns
    the tree kill and the bounded final read.
    """
    return _run_codex_process(command, prompt, cwd, timeout_seconds=timeout_seconds)


def _create_bounded_session(
    request: ForwardArmRequest,
    *,
    config: CodexExecConfig,
    verify: Callable[..., Any],
    capture_trace: Callable[..., str],
) -> ForwardArmSession:
    return create_codex_forward_arm_session(
        request,
        config=config,
        verify=verify,
        capture_trace=capture_trace,
        run_process=lambda command, prompt, cwd: run_bounded_process(
            command,
            prompt,
            cwd,
            timeout_seconds=config.timeout_seconds,
        ),
    )


def make_bounded_session_factory(**kwargs: Any) -> Callable[[ForwardArmRequest], ForwardArmSession]:
    """Bound each arm without treating ordinary non-completion as a pair failure."""
    return make_evaluator_session_factory(
        **kwargs, create_session=_create_bounded_session
    )


def make_fail_fast_session_factory(**kwargs: Any) -> Callable[[ForwardArmRequest], ForwardArmSession]:
    """Persist each trace, then refuse to dispatch another arm after failure."""
    base_factory = make_evaluator_session_factory(
        **kwargs, create_session=_create_bounded_session
    )

    def create(request: ForwardArmRequest) -> ForwardArmSession:
        session = base_factory(request)

        def run(agent_input: ForwardAgentInput):
            execution = session.run(agent_input)
            reason = None
            if not execution.completed:
                reason = "incomplete_turn"
            elif (
                execution.input_tokens is None
                or execution.cached_tokens is None
                or execution.output_tokens is None
            ):
                reason = "missing_usage"
            elif execution.cached_tokens > execution.input_tokens:
                reason = "impossible_cache"
            if reason is not None:
                raise ForwardPilotEarlyStop(
                    {
                        "arm": request.arm,
                        "reason": reason,
                        "trace_artifact_id": execution.trace_artifact_id,
                        "elapsed_seconds": execution.elapsed_seconds,
                        "completed": execution.completed,
                    }
                )
            return execution

        def verify(worktree: Path, changed_paths: tuple[str, ...]):
            evidence = session.verify(worktree, changed_paths)
            if not evidence.is_accepted_for(request.task):
                raise ForwardPilotEarlyStop(
                    {
                        "arm": request.arm,
                        "reason": "verification_rejected",
                        "changed_paths": list(changed_paths),
                    }
                )
            return evidence

        return ForwardArmSession(
            session_id=session.session_id,
            evidence_store_id=session.evidence_store_id,
            run=run,
            verify=verify,
            close=session.close,
        )

    return create
