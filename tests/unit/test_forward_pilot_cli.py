from __future__ import annotations

from argparse import Namespace
from pathlib import Path

from chips.evaluation.forward import ForwardTask
from chips.evaluation.forward_pilot_cli import build_forward_pilot_config


def test_config_threads_required_repository_identity_to_runtime() -> None:
    arguments = Namespace(
        repository=Path("repository"),
        base_revision="a" * 40,
        database_url="postgresql://example/chips_replay_forward_cli",
        baseline_worktree_root=Path("baselines"),
        arm_worktree_root=Path("arms"),
        evaluator_root=Path("evaluator"),
        evaluation_id="evaluation",
        dependency_lock_identity="lock",
        environment_identity="environment",
        embedding_base_url="http://localhost:8080",
        embedding_model="e5",
        embedding_version="version",
        embedding_dimensions=768,
        embedding_api_style="openai",
        artifact_tenant_id="evaluator",
        brief_tenant_id=None,
        codex_model=None,
        repository_id="21c77b12-5231-4153-a4cd-9b80ce8a7059",
        harvester_embedding_base_url="http://localhost:11434",
        harvester_embedding_model="intfloat/multilingual-e5-base",
        baseline_python_executable="frozen-python",
    )

    config = build_forward_pilot_config(
        arguments,
        make_task=lambda revision: ForwardTask(
            "forward-cli", "Task", revision, "contract:forward-cli", "feature", ("contract:forward-cli",)
        ),
        harness_task="forward-cli",
    )

    assert str(config.runtime_config.repository_id) == arguments.repository_id
    assert config.runtime_config.ollama_base_url == arguments.harvester_embedding_base_url
    assert config.runtime_config.ollama_model == arguments.harvester_embedding_model
    assert config.baseline_python_executable == arguments.baseline_python_executable
