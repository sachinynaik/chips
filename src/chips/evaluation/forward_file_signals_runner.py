"""Live composition for the evaluator-owned file-signals forward pilot."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from chips.evaluation.codex_exec_runner import CodexExecConfig
from chips.evaluation.evaluator_snapshots import EvaluatorSnapshotRepository
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_artifacts import (
    ForwardPilotPersistence,
    ForwardPilotReproducibility,
    persist_forward_pilot,
)
from chips.evaluation.forward_execution import ChangedPathObserver, PersistedBriefResolver
from chips.evaluation.forward_file_signals_plan import make_file_signal_forward_verification_plan
from chips.evaluation.forward_launch import (
    make_evaluator_session_factory,
    run_frozen_forward_pilot,
)
from chips.evaluation.forward_orchestration import CleanForwardPilotRun
from chips.evaluation.forward_snapshot_resolver import make_snapshot_persisted_brief_resolver
from chips.evaluation.runtime import ForwardTaskEvidence, ReplayRuntimeConfig
from chips.evaluation.forward_verifier import execute_forward_baseline_preflight
from chips.verifier.artifact_repository import VerificationArtifactRepository
from chips.verifier.execution import VerificationArtifactWriter


class _ClosableConnection(Protocol):
    def close(self) -> None: ...


ConnectionFactory = Callable[[], Any]
PlanFactory = Callable[..., Any]
ArtifactWriterFactory = Callable[[ConnectionFactory], VerificationArtifactWriter]
SnapshotResolverFactory = Callable[[ConnectionFactory, str | None], PersistedBriefResolver]


def make_evaluator_verification_environment(*, database_url: str) -> dict[str, str]:
    """Build the isolated environment shared by every evaluator-owned check.

    The external property suites are intentionally skipped in ordinary repository
    runs.  Forward-pilot verification is the sole execution path that enables
    them, preventing an agent candidate from passing because a contract test was
    silently skipped.
    """

    database_root_url = database_url.rsplit("/", 1)[0] + "/postgres"
    return {
        "CHIPS_DB_URL": database_url,
        "CHIPS_TEST_DB_ROOT_URL": database_root_url,
        "CHIPS_EVALUATOR_RUN": "1",
    }


@dataclass(frozen=True, slots=True)
class ForwardPilotConfig:
    """All explicit inputs needed for a reproducible two-arm evaluator run."""

    task: ForwardTask
    repository: Path
    baseline_worktree_root: Path
    arm_worktree_root: Path
    runtime_config: ReplayRuntimeConfig
    artifact_tenant_id: str
    brief_tenant_id: str | None
    environment: Mapping[str, str]
    daemon_kwargs: Mapping[str, Any]
    evaluator_root: Path
    codex_config: CodexExecConfig
    evaluation_id: str
    reproducibility: ForwardPilotReproducibility
    baseline_python_executable: str | None = None

    def __post_init__(self) -> None:
        if not self.artifact_tenant_id.strip():
            raise ValueError("artifact_tenant_id must be nonblank for append-only evaluator artifacts")
        if self.brief_tenant_id is not None and not self.brief_tenant_id.strip():
            raise ValueError("brief_tenant_id must be nonblank when supplied")
        if not self.evaluation_id.strip():
            raise ValueError("evaluation_id must be nonblank")


@dataclass(frozen=True, slots=True)
class ForwardPilotRun:
    clean_run: CleanForwardPilotRun
    persistence: ForwardPilotPersistence


# Kept as public aliases while consumers migrate to task-neutral names.
ForwardFileSignalsPilotConfig = ForwardPilotConfig
ForwardFileSignalsPilotRun = ForwardPilotRun


class _LazyVerificationArtifactWriter:
    """Open evaluator storage only after frozen provisioning has migrated it."""

    def __init__(self, connection_factory: ConnectionFactory) -> None:
        self._connection_factory = connection_factory

    def capture(
        self,
        tenant_id: str,
        artifact_id: str,
        source_kind: str,
        payload: Mapping[str, Any],
    ) -> bool:
        connection = self._connection_factory()
        try:
            return VerificationArtifactRepository(connection).capture(
                tenant_id,
                artifact_id,
                source_kind,
                payload,
            )
        finally:
            _close_connection(connection)


def make_lazy_artifact_writer(connection_factory: ConnectionFactory) -> VerificationArtifactWriter:
    """Avoid connecting to a task database before frozen provisioning creates it."""
    return _LazyVerificationArtifactWriter(connection_factory)


def make_lazy_snapshot_resolver(
    connection_factory: ConnectionFactory,
    tenant_id: str | None,
) -> PersistedBriefResolver:
    """Resolve the persisted treatment brief only after the compiler has stored it."""

    def resolve(task: ForwardTask, brief_artifact_id: str) -> PersistedBrief | None:
        connection = connection_factory()
        try:
            repository = EvaluatorSnapshotRepository(connection)
            return make_snapshot_persisted_brief_resolver(repository, tenant_id=tenant_id)(
                task,
                brief_artifact_id,
            )
        finally:
            _close_connection(connection)

    return resolve


def run_forward_pilot(
    config: ForwardPilotConfig,
    *,
    connection_factory: ConnectionFactory,
    observe_changed_paths: ChangedPathObserver,
    make_plan: PlanFactory,
    make_writer: ArtifactWriterFactory = make_lazy_artifact_writer,
    make_resolver: SnapshotResolverFactory = make_lazy_snapshot_resolver,
    make_session_factory: Callable[..., Any] = make_evaluator_session_factory,
    run_pilot: Callable[..., CleanForwardPilotRun] = run_frozen_forward_pilot,
    persist: Callable[..., ForwardPilotPersistence] = persist_forward_pilot,
) -> ForwardPilotRun:
    """Run and persist the complete, evaluator-owned counterbalanced pilot."""
    verification_plan = make_plan(
        evaluator_root=config.evaluator_root,
        tenant_id=config.artifact_tenant_id,
    )
    artifact_writer = make_writer(connection_factory)
    resolver = make_resolver(connection_factory, config.brief_tenant_id)
    session_kwargs: dict[str, Any] = {
        "codex_config": config.codex_config,
        "verification_plan": verification_plan,
        "artifact_writer": artifact_writer,
    }
    verification_environment = make_evaluator_verification_environment(
        database_url=config.runtime_config.database_url,
    )
    session_kwargs["verification_environment"] = verification_environment
    session_factory = make_session_factory(**session_kwargs)
    def pre_dispatch(
        task: ForwardTask,
        evidence: ForwardTaskEvidence,
        persisted_brief: PersistedBrief,
    ) -> None:
        result = execute_forward_baseline_preflight(
            verification_plan,
            worktree=evidence.worktree,
            artifact_writer=artifact_writer,
            environment=verification_environment,
        )
        if result.outcome != "accepted":
            artifact_writer.capture(
                config.artifact_tenant_id,
                f"forward-preflight:{config.evaluation_id}",
                "forward_pilot_preflight",
                {
                    "evaluation_id": config.evaluation_id,
                    "worktree": str(evidence.worktree),
                    "verification": result.to_payload(),
                },
            )
            raise ValueError("forward pilot baseline preflight rejected; no agent arms were dispatched")

    pilot_kwargs: dict[str, Any] = {
        "repository": config.repository,
        "baseline_worktree_root": config.baseline_worktree_root,
        "arm_worktree_root": config.arm_worktree_root,
        "runtime_config": config.runtime_config,
        "tenant_id": config.brief_tenant_id,
        "environment": config.environment,
        "daemon_kwargs": config.daemon_kwargs,
        "connection_factory": connection_factory,
        "resolve_persisted_brief": resolver,
        "session_factory": session_factory,
        "observe_changed_paths": observe_changed_paths,
        "pre_dispatch": pre_dispatch,
    }
    if config.baseline_python_executable is not None:
        pilot_kwargs["baseline_python_executable"] = config.baseline_python_executable
    clean_run = run_pilot(
        config.task,
        **pilot_kwargs,
    )
    persistence = persist(
        artifact_writer,
        tenant_id=config.artifact_tenant_id,
        evaluation_id=config.evaluation_id,
        pilot=clean_run.pilot,
        reproducibility=config.reproducibility,
    )
    return ForwardPilotRun(clean_run=clean_run, persistence=persistence)


def run_file_signals_forward_pilot(
    config: ForwardPilotConfig,
    *,
    connection_factory: ConnectionFactory,
    observe_changed_paths: ChangedPathObserver,
    make_plan: PlanFactory = make_file_signal_forward_verification_plan,
    make_writer: ArtifactWriterFactory = make_lazy_artifact_writer,
    make_resolver: SnapshotResolverFactory = make_lazy_snapshot_resolver,
    make_session_factory: Callable[..., Any] = make_evaluator_session_factory,
    run_pilot: Callable[..., CleanForwardPilotRun] = run_frozen_forward_pilot,
    persist: Callable[..., ForwardPilotPersistence] = persist_forward_pilot,
) -> ForwardPilotRun:
    """Compatibility entry point for the file-signals evaluator contract."""

    return run_forward_pilot(
        config,
        connection_factory=connection_factory,
        observe_changed_paths=observe_changed_paths,
        make_plan=make_plan,
        make_writer=make_writer,
        make_resolver=make_resolver,
        make_session_factory=make_session_factory,
        run_pilot=run_pilot,
        persist=persist,
    )


def _close_connection(connection: object) -> None:
    close = getattr(connection, "close", None)
    if callable(close):
        close()
