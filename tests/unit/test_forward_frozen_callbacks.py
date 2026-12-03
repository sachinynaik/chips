from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from chips.evaluation.environment import ReplayDatabaseTarget
from chips.evaluation.forward import ForwardTask, PersistedBrief
from chips.evaluation.forward_baseline import ForwardBaseline
from chips.evaluation.forward_frozen_callbacks import make_frozen_source_callbacks
from chips.evaluation.runtime import ForwardTaskEvidence, ReplayRuntimeConfig


def _task() -> ForwardTask:
    return ForwardTask(
        task_id="forward-frozen-callbacks",
        task_text="Compile only from frozen evidence.",
        base_revision="a" * 40,
        acceptance_contract_artifact_id="contract:forward-frozen-callbacks",
        task_kind="feature",
        source_refs=("contract:forward-frozen-callbacks",),
    )


def test_callbacks_bind_baseline_harvest_and_compiler_to_the_same_evidence_target(
    tmp_path: Path,
) -> None:
    task = _task()
    baseline = ForwardBaseline(
        task_id=task.task_id,
        repository=tmp_path / "source",
        base_revision=task.base_revision,
        worktree=tmp_path / "baseline",
    )
    target = ReplayDatabaseTarget(
        "postgresql://example/chips_replay_forward_frozen_callbacks",
        "chips_replay_forward_frozen_callbacks",
        task.task_id,
    )
    evidence = ForwardTaskEvidence(task.task_id, task.base_revision, target, baseline.worktree, 7)
    calls: list[tuple[str, dict[str, Any]]] = []

    def provisioner(task_: ForwardTask, **kwargs: Any) -> ForwardTaskEvidence:
        calls.append(("harvest", kwargs))
        assert task_ is task
        return evidence

    def compiler(task_: ForwardTask, **kwargs: Any) -> PersistedBrief:
        calls.append(("compile", kwargs))
        assert task_ is task
        return cast(PersistedBrief, object())

    callbacks = make_frozen_source_callbacks(
        tenant_id="tenant-a",
        repository_id="21c77b12-5231-4153-a4cd-9b80ce8a7059",
        environment={"CHIPS_EMBEDDING_PROVIDER": "e5"},
        daemon_kwargs={"poll_interval": 60},
        connection_factory=cast(Any, object()),
        baseline_python_executable="frozen-python",
        provisioner=provisioner,
        compiler=compiler,
    )

    returned_evidence = callbacks.provision_evidence(
        task,
        baseline=baseline,
        config=ReplayRuntimeConfig(database_url="postgresql://example/caller-selected"),
    )
    persisted = callbacks.prepare_persisted_brief(task, returned_evidence)

    assert returned_evidence is evidence
    assert persisted is not None
    assert calls == [
        (
            "harvest",
            {
                "worktree": baseline.worktree,
                "config": ReplayRuntimeConfig(database_url="postgresql://example/caller-selected"),
                "environment": {"CHIPS_EMBEDDING_PROVIDER": "e5"},
                "daemon_kwargs": {"poll_interval": 60},
                "assert_fresh": callbacks.assert_fresh,
                "migrate": callbacks.migrate,
                # E1: evidence is harvested in the compiler's repository scope.
                "repository_id": "21c77b12-5231-4153-a4cd-9b80ce8a7059",
                "tenant_id": "tenant-a",
            },
        ),
        (
            "compile",
            {
                "worktree": baseline.worktree,
                "tenant_id": "tenant-a",
                "repository_id": "21c77b12-5231-4153-a4cd-9b80ce8a7059",
                "database_url": target.url,
                "environment": {"CHIPS_EMBEDDING_PROVIDER": "e5"},
                "connection_factory": callbacks.connection_factory,
                "python_executable": "frozen-python",
            },
        ),
    ]


def test_callbacks_freeze_caller_owned_environment_and_daemon_configuration(tmp_path: Path) -> None:
    task = _task()
    baseline = ForwardBaseline(task.task_id, tmp_path / "source", task.base_revision, tmp_path / "baseline")
    target = ReplayDatabaseTarget("postgresql://example/chips_replay_frozen", "chips_replay_frozen", task.task_id)
    evidence = ForwardTaskEvidence(task.task_id, task.base_revision, target, baseline.worktree, 1)
    environment = {"CHIPS_EMBEDDING_PROVIDER": "e5"}
    daemon_kwargs: dict[str, Any] = {"embedding_environment": {"model": "frozen"}}
    received: dict[str, Any] = {}

    def provisioner(task_: ForwardTask, **kwargs: Any) -> ForwardTaskEvidence:
        received.update(kwargs)
        return evidence

    callbacks = make_frozen_source_callbacks(
        tenant_id=None,
        repository_id="21c77b12-5231-4153-a4cd-9b80ce8a7059",
        environment=environment,
        daemon_kwargs=daemon_kwargs,
        connection_factory=cast(Any, object()),
        provisioner=provisioner,
        compiler=cast(Any, object()),
    )
    environment["CHIPS_EMBEDDING_PROVIDER"] = "mutated"
    daemon_kwargs["embedding_environment"]["model"] = "mutated"

    callbacks.provision_evidence(
        task,
        baseline=baseline,
        config=ReplayRuntimeConfig(database_url="postgresql://example/caller-selected"),
    )

    assert received["environment"] == {"CHIPS_EMBEDDING_PROVIDER": "e5"}
    assert received["daemon_kwargs"] == {"embedding_environment": {"model": "frozen"}}
