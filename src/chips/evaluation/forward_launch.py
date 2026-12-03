"""Executable composition boundary for frozen-source forward pilots."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_execution import (
    ChangedPathObserver,
    CounterbalancedForwardPilot,
    ForwardArmRequest,
    ForwardArmSession,
    ForwardArmSessionFactory,
    PersistedBriefResolver,
)
from chips.evaluation.forward_frozen_callbacks import make_frozen_source_callbacks
from chips.evaluation.forward_orchestration import CleanForwardPilotRun, run_clean_forward_pilot
from chips.evaluation.runtime import ReplayRuntimeConfig
from chips.evaluation.codex_exec_runner import CodexExecConfig, create_codex_forward_arm_session
from chips.evaluation.forward_verifier import ForwardVerificationPlan, execute_forward_verification
from chips.verifier.execution import VerificationArtifactWriter


ForwardPilotDispatcher = Callable[..., CounterbalancedForwardPilot]
ForwardPilotOrchestrator = Callable[..., CleanForwardPilotRun]
ForwardSessionCreator = Callable[..., ForwardArmSession]
ForwardVerifierExecutor = Callable[..., Any]


def make_evaluator_session_factory(
    *,
    codex_config: CodexExecConfig,
    verification_plan: ForwardVerificationPlan,
    artifact_writer: VerificationArtifactWriter,
    create_session: ForwardSessionCreator = create_codex_forward_arm_session,
    execute_verification: ForwardVerifierExecutor = execute_forward_verification,
    verification_environment: Mapping[str, str] | None = None,
) -> ForwardArmSessionFactory:
    """Give every fresh Codex arm the same evaluator-owned verification closure."""

    def capture_trace(request: ForwardArmRequest, agent_input, process_output, prompt: str, execution) -> str:
        """Persist an uncompressed prompt/JSONL trace for later evaluator audit."""
        payload = {
            "schema_version": 1,
            "task_id": request.task.task_id,
            "arm": request.arm,
            "worktree": str(request.worktree),
            "brief_artifact_id": (
                request.persisted_brief.brief_artifact_id if request.persisted_brief is not None else None
            ),
            "prompt": prompt,
            "raw_jsonl": process_output.stdout,
            "returncode": process_output.returncode,
            "execution": {
                "tool_calls": execution.tool_calls,
                "elapsed_seconds": execution.elapsed_seconds,
                "completed": execution.completed,
                "input_tokens": execution.input_tokens,
                "output_tokens": execution.output_tokens,
                "cached_tokens": execution.cached_tokens,
                "tool_errors": execution.tool_errors,
                "repair_loops": execution.repair_loops,
            },
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        artifact_id = f"forward-agent-trace:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"
        artifact_writer.capture(
            verification_plan.execution_plan.tenant_id,
            artifact_id,
            "forward_agent_trace",
            payload,
        )
        return artifact_id

    def verify(worktree: Path, changed_paths: tuple[str, ...]) -> Any:
        verification_kwargs: dict[str, Any] = {
            "worktree": worktree,
            "changed_paths": changed_paths,
            "artifact_writer": artifact_writer,
        }
        if verification_environment is not None:
            verification_kwargs["environment"] = verification_environment
        return execute_verification(
            verification_plan,
            **verification_kwargs,
        )

    def create(request: ForwardArmRequest) -> ForwardArmSession:
        return create_session(request, config=codex_config, verify=verify, capture_trace=capture_trace)

    return create


def run_frozen_forward_pilot(
    task: ForwardTask,
    *,
    repository: Path,
    baseline_worktree_root: Path,
    arm_worktree_root: Path,
    runtime_config: ReplayRuntimeConfig,
    tenant_id: str | None,
    environment: Mapping[str, str],
    daemon_kwargs: Mapping[str, Any],
    connection_factory: Callable[[], Any],
    resolve_persisted_brief: PersistedBriefResolver,
    session_factory: ForwardArmSessionFactory,
    observe_changed_paths: ChangedPathObserver,
    pre_dispatch: Callable[..., None] | None = None,
    dispatch_pilot: ForwardPilotDispatcher | None = None,
    run_orchestration: ForwardPilotOrchestrator = run_clean_forward_pilot,
    baseline_python_executable: str | None = None,
) -> CleanForwardPilotRun:
    """Run orchestration with evidence and treatment compilation fixed to baseline source."""
    if runtime_config.repository_id is None:
        raise ValueError("forward pilot requires an explicit repository_id")
    frozen_daemon_kwargs = {
        "ollama_base_url": runtime_config.ollama_base_url,
        "ollama_model": runtime_config.ollama_model,
        **daemon_kwargs,
    }
    frozen_environment = {
        **environment,
        # Historical baselines only know the Ollama contract. The evaluator
        # adapts that contract to SIE without changing frozen source.
        "OLLAMA_BASE_URL": runtime_config.ollama_base_url,
        "OLLAMA_MODEL": runtime_config.ollama_model,
    }
    callbacks = make_frozen_source_callbacks(
        tenant_id=tenant_id,
        repository_id=runtime_config.repository_id,
        environment=frozen_environment,
        daemon_kwargs=frozen_daemon_kwargs,
        connection_factory=connection_factory,
        baseline_python_executable=baseline_python_executable,
    )
    kwargs: dict[str, Any] = {
        "repository": repository,
        "baseline_worktree_root": baseline_worktree_root,
        "arm_worktree_root": arm_worktree_root,
        "runtime_config": runtime_config,
        "prepare_persisted_brief": callbacks.prepare_persisted_brief,
        "provision_evidence": callbacks.provision_evidence,
        "resolve_persisted_brief": resolve_persisted_brief,
        "session_factory": session_factory,
        "observe_changed_paths": observe_changed_paths,
    }
    if dispatch_pilot is not None:
        kwargs["dispatch_pilot"] = dispatch_pilot
    if pre_dispatch is not None:
        kwargs["pre_dispatch"] = pre_dispatch
    return run_orchestration(task, **kwargs)
