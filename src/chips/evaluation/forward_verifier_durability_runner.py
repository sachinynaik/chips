"""Live composition for the evaluator-owned durability forward pilot."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from chips.evaluation.forward_execution import ChangedPathObserver
from chips.evaluation.forward_file_signals_runner import (
    ArtifactWriterFactory,
    ConnectionFactory,
    ForwardPilotConfig,
    ForwardPilotRun,
    PlanFactory,
    SnapshotResolverFactory,
    make_lazy_artifact_writer,
    make_lazy_snapshot_resolver,
    run_forward_pilot,
)
from chips.evaluation.forward_launch import (
    make_evaluator_session_factory,
    run_frozen_forward_pilot,
)
from chips.evaluation.forward_orchestration import CleanForwardPilotRun
from chips.evaluation.forward_verifier_durability_plan import (
    make_verifier_durability_forward_verification_plan,
)
from chips.evaluation.forward_artifacts import ForwardPilotPersistence, persist_forward_pilot


def run_verifier_durability_forward_pilot(
    config: ForwardPilotConfig,
    *,
    connection_factory: ConnectionFactory,
    observe_changed_paths: ChangedPathObserver,
    make_plan: PlanFactory = make_verifier_durability_forward_verification_plan,
    make_writer: ArtifactWriterFactory = make_lazy_artifact_writer,
    make_resolver: SnapshotResolverFactory = make_lazy_snapshot_resolver,
    make_session_factory: Callable[..., Any] = make_evaluator_session_factory,
    run_pilot: Callable[..., CleanForwardPilotRun] = run_frozen_forward_pilot,
    persist: Callable[..., ForwardPilotPersistence] = persist_forward_pilot,
) -> ForwardPilotRun:
    """Run the durability pilot through the shared isolated-pilot lifecycle."""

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
