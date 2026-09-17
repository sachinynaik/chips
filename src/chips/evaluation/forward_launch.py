"""Executable composition boundary for frozen-source forward pilots."""

from __future__ import annotations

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
) -> ForwardArmSessionFactory:
    """Give every fresh Codex arm the same evaluator-owned verification closure."""

    def verify(worktree: Path, changed_paths: tuple[str, ...]) -> Any:
        return execute_verification(
            verification_plan,
            worktree=worktree,
            changed_paths=changed_paths,
            artifact_writer=artifact_writer,
        )

    def create(request: ForwardArmRequest) -> ForwardArmSession:
        return create_session(request, config=codex_config, verify=verify)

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
) -> CleanForwardPilotRun:
    """Run orchestration with evidence and treatment compilation fixed to baseline source."""
    if runtime_config.repository_id is None:
        raise ValueError("forward pilot requires an explicit repository_id")
    callbacks = make_frozen_source_callbacks(
        tenant_id=tenant_id,
        repository_id=runtime_config.repository_id,
        environment=environment,
        daemon_kwargs=daemon_kwargs,
        connection_factory=connection_factory,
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
