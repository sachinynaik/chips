"""Live composition for the evaluator-owned durability forward pilot."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path
import sys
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

    python_executable = config.baseline_python_executable or sys.executable
    pyrefly_executable = (
        str(Path(python_executable).with_name("pyrefly.exe"))
        if config.baseline_python_executable is not None
        else "pyrefly"
    )
    plan_factory = partial(
        make_plan,
        python_executable=python_executable,
        pyrefly_executable=pyrefly_executable,
    )

    return run_forward_pilot(
        config,
        connection_factory=connection_factory,
        observe_changed_paths=observe_changed_paths,
        make_plan=plan_factory,
        make_writer=make_writer,
        make_resolver=make_resolver,
        make_session_factory=make_session_factory,
        run_pilot=run_pilot,
        persist=persist,
    )
