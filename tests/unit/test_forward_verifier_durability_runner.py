from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import chips.evaluation.forward_verifier_durability_runner as runner
from chips.evaluation.forward_artifacts import ForwardPilotReproducibility
from chips.evaluation.forward_file_signals_runner import ForwardPilotConfig
from chips.evaluation.forward_verifier_durability_plan import (
    make_verifier_durability_forward_task,
)
from chips.evaluation.runtime import ReplayRuntimeConfig


def _config(tmp_path: Path) -> ForwardPilotConfig:
    return ForwardPilotConfig(
        task=make_verifier_durability_forward_task("a" * 40),
        repository=tmp_path / "repository",
        baseline_worktree_root=tmp_path / "baselines",
        arm_worktree_root=tmp_path / "arms",
        runtime_config=ReplayRuntimeConfig(database_url="postgresql://example/durability"),
        artifact_tenant_id="evaluator",
        brief_tenant_id=None,
        environment={"CHIPS_EMBEDDING_PROVIDER": "e5"},
        daemon_kwargs={"poll_interval": 60},
        evaluator_root=tmp_path / "evaluator",
        codex_config=cast(Any, object()),
        evaluation_id="verifier-durability-pilot-1",
        reproducibility=ForwardPilotReproducibility(
            dependency_lock_identity="lock:1",
            model_config={"model": "test"},
            harness_config={"harness": "test"},
            tool_permissions=("workspace-write",),
            environment_identity="env:1",
            budget={"seconds": 1},
        ),
    )


def test_durability_runner_delegates_to_the_generic_lifecycle(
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

    result = runner.run_verifier_durability_forward_pilot(
        config,
        connection_factory=cast(Any, object()),
        observe_changed_paths=cast(Any, object()),
    )

    assert result is expected
    assert observed["config"] is config
    assert observed["make_plan"].func is runner.make_verifier_durability_forward_verification_plan
    assert observed["make_plan"].keywords["python_executable"]
