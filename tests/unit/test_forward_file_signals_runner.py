from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

import chips.evaluation.forward_file_signals_runner as runner
from chips.compiler.verification import VerificationCheck, VerificationResult
from chips.evaluation.forward_artifacts import ForwardPilotReproducibility
from chips.evaluation.forward_file_signals_plan import make_file_signals_forward_task
from chips.evaluation.forward_file_signals_runner import (
    ForwardFileSignalsPilotConfig,
    make_lazy_artifact_writer,
    make_lazy_snapshot_resolver,
    run_forward_pilot,
    run_file_signals_forward_pilot,
)
from chips.evaluation.runtime import ReplayRuntimeConfig


def _config(tmp_path: Path) -> ForwardFileSignalsPilotConfig:
    return ForwardFileSignalsPilotConfig(
        task=make_file_signals_forward_task("a" * 40),
        repository=tmp_path / "repository",
        baseline_worktree_root=tmp_path / "baselines",
        arm_worktree_root=tmp_path / "arms",
        runtime_config=ReplayRuntimeConfig(database_url="postgresql://example/file_signals"),
        artifact_tenant_id="evaluator",
        brief_tenant_id=None,
        environment={"CHIPS_EMBEDDING_PROVIDER": "e5"},
        daemon_kwargs={"poll_interval": 60},
        evaluator_root=tmp_path / "evaluator",
        codex_config=cast(Any, object()),
        evaluation_id="file-signals-pilot-1",
        reproducibility=ForwardPilotReproducibility(
            dependency_lock_identity="lock:1",
            model_config={"model": "test"},
            harness_config={"harness": "test"},
            tool_permissions=("workspace-write",),
            environment_identity="env:1",
            budget={"seconds": 1},
        ),
    )


def test_runner_composes_lazy_evaluator_artifacts_only_after_frozen_pilot(
    tmp_path: Path,
) -> None:
    config = _config(tmp_path)
    observed: dict[str, object] = {}
    lazy_writer = object()
    resolver = object()
    plan = object()
    session_factory = object()
    connection_factory = object()
    observe_changed_paths = object()
    clean_run = SimpleNamespace(pilot="pilot")

    result = run_forward_pilot(
        config,
        connection_factory=cast(Any, connection_factory),
        observe_changed_paths=cast(Any, observe_changed_paths),
        make_plan=lambda **kwargs: (observed.setdefault("plan", kwargs), plan)[1],
        make_writer=lambda connection_factory_: (
            observed.setdefault("writer_factory", connection_factory_), lazy_writer
        )[1],
        make_resolver=lambda connection_factory_, tenant_id: (
            observed.setdefault("resolver_factory", (connection_factory_, tenant_id)), resolver
        )[1],
        make_session_factory=lambda **kwargs: (observed.setdefault("session", kwargs), session_factory)[1],
        run_pilot=lambda task, **kwargs: (observed.setdefault("pilot", (task, kwargs)), clean_run)[1],
        persist=lambda writer, **kwargs: (observed.setdefault("persist", (writer, kwargs)), "stored")[1],
    )

    assert result.clean_run is clean_run
    assert result.persistence == "stored"
    assert observed["plan"] == {"evaluator_root": config.evaluator_root, "tenant_id": "evaluator"}
    assert observed["writer_factory"] is connection_factory
    assert observed["resolver_factory"] == (connection_factory, None)
    assert observed["session"] == {
        "codex_config": config.codex_config,
        "verification_plan": plan,
        "artifact_writer": lazy_writer,
        "verification_environment": {
            "CHIPS_DB_URL": config.runtime_config.database_url,
            "CHIPS_TEST_DB_ROOT_URL": "postgresql://example/postgres",
            "CHIPS_EVALUATOR_RUN": "1",
        },
    }
    pilot_task, pilot_kwargs = observed["pilot"]
    assert pilot_task is config.task
    assert {key: value for key, value in pilot_kwargs.items() if key != "pre_dispatch"} == {
            "repository": config.repository,
            "baseline_worktree_root": config.baseline_worktree_root,
            "arm_worktree_root": config.arm_worktree_root,
            "runtime_config": config.runtime_config,
            "tenant_id": None,
            "environment": config.environment,
            "daemon_kwargs": config.daemon_kwargs,
            "connection_factory": connection_factory,
            "resolve_persisted_brief": resolver,
            "session_factory": session_factory,
            "observe_changed_paths": observe_changed_paths,
    }
    assert callable(pilot_kwargs["pre_dispatch"])
    assert observed["persist"] == (
        lazy_writer,
        {
            "tenant_id": "evaluator",
            "evaluation_id": "file-signals-pilot-1",
            "pilot": "pilot",
            "reproducibility": config.reproducibility,
        },
    )


def test_file_signals_entrypoint_delegates_to_the_generic_runner(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config = _config(tmp_path)
    expected = object()
    observed: dict[str, object] = {}

    def generic(config_, **kwargs):
        observed["config"] = config_
        observed.update(kwargs)
        return expected

    monkeypatch.setattr(runner, "run_forward_pilot", generic)

    result = run_file_signals_forward_pilot(
        config,
        connection_factory=cast(Any, object()),
        observe_changed_paths=cast(Any, object()),
    )

    assert result is expected
    assert observed["config"] is config
    assert callable(observed["make_plan"])


def test_runner_persists_rejected_preflight_before_dispatching_no_arms(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config = _config(tmp_path)
    captures: list[tuple[str, str, str, dict[str, object]]] = []
    preflight = VerificationResult.from_checks(
        [VerificationCheck("full-suite", "test", "failed", ("test:full-suite",))]
    )

    class Writer:
        def capture(self, tenant_id, artifact_id, source_kind, payload):
            captures.append((tenant_id, artifact_id, source_kind, payload))
            return True

    monkeypatch.setattr(
        runner,
        "execute_forward_baseline_preflight",
        lambda *args, **kwargs: preflight,
    )

    with pytest.raises(ValueError, match="baseline preflight rejected"):
        run_file_signals_forward_pilot(
            config,
            connection_factory=cast(Any, object()),
            observe_changed_paths=cast(Any, object()),
            make_plan=lambda **kwargs: object(),
            make_writer=lambda connection_factory: Writer(),
            make_resolver=lambda connection_factory, tenant_id: object(),
            make_session_factory=lambda **kwargs: object(),
            run_pilot=lambda task, **kwargs: kwargs["pre_dispatch"](
                task,
                SimpleNamespace(worktree=tmp_path / "frozen-base"),
                SimpleNamespace(),
            ),
            persist=lambda *args, **kwargs: pytest.fail("rejected preflight must not persist a pilot"),
        )

    assert captures == [
        (
            "evaluator",
            "forward-preflight:file-signals-pilot-1",
            "forward_pilot_preflight",
            {
                "evaluation_id": "file-signals-pilot-1",
                "worktree": str(tmp_path / "frozen-base"),
                "verification": preflight.to_payload(),
            },
        )
    ]


def test_lazy_artifact_writer_opens_and_closes_only_for_capture(monkeypatch) -> None:
    opened: list[object] = []
    captured: list[tuple[object, tuple[object, ...]]] = []

    class Connection:
        closed = False

        def close(self) -> None:
            self.closed = True

    class Repository:
        def __init__(self, connection: object) -> None:
            captured.append((connection, ()))

        def capture(self, *args: object) -> bool:
            captured[-1] = (captured[-1][0], args)
            return True

    def open_connection() -> Connection:
        connection = Connection()
        opened.append(connection)
        return connection

    monkeypatch.setattr(runner, "VerificationArtifactRepository", Repository)
    writer = make_lazy_artifact_writer(open_connection)

    assert opened == []
    assert writer.capture("evaluator", "artifact", "test", {"value": 1}) is True
    assert len(opened) == 1
    assert opened[0].closed is True
    assert captured == [(opened[0], ("evaluator", "artifact", "test", {"value": 1}))]


def test_lazy_snapshot_resolver_opens_and_closes_at_resolution(monkeypatch) -> None:
    opened: list[object] = []
    received: list[tuple[object, str | None, object, str]] = []

    class Connection:
        closed = False

        def close(self) -> None:
            self.closed = True

    class Repository:
        def __init__(self, connection: object) -> None:
            self.connection = connection

    def open_connection() -> Connection:
        connection = Connection()
        opened.append(connection)
        return connection

    def make_resolver(repository: Repository, *, tenant_id: str | None):
        def resolve(task: object, artifact_id: str) -> str:
            received.append((repository.connection, tenant_id, task, artifact_id))
            return "persisted"

        return resolve

    monkeypatch.setattr(runner, "EvaluatorSnapshotRepository", Repository)
    monkeypatch.setattr(runner, "make_snapshot_persisted_brief_resolver", make_resolver)
    resolver = make_lazy_snapshot_resolver(open_connection, None)
    task = object()

    assert opened == []
    assert resolver(task, "brief:example") == "persisted"
    assert len(opened) == 1
    assert opened[0].closed is True
    assert received == [(opened[0], None, task, "brief:example")]
