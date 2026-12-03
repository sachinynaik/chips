from __future__ import annotations

import argparse

from chips.evaluation.forward_requirement_coverage_cli import build_config
from chips.evaluation.forward_requirement_coverage_plan import REQUIREMENT_COVERAGE_TASK_ID


def test_requirement_coverage_cli_builds_the_declared_task_and_explicit_luna_model() -> None:
    args = argparse.Namespace(
        repository="C:/e/chips-current-source-r3",
        repository_id="81d0ad2c-cc75-4a20-bf17-cf6f1e7d22aa",
        base_revision="e" * 40,
        database_url="postgresql://postgres:postgres@127.0.0.1:5498/chips_eval",
        baseline_worktree_root="C:/e/baseline",
        arm_worktree_root="C:/e/arms",
        evaluator_root="C:/e/evaluator",
        evaluation_id="requirement-coverage-v2-luna",
        dependency_lock_identity="uv.lock:fixture",
        environment_identity="e5:fixture",
        embedding_base_url="http://127.0.0.1:38002",
        embedding_model="intfloat/multilingual-e5-base",
        embedding_version="local-azimuth-e5-base-unverified-revision",
        embedding_dimensions=768,
        embedding_api_style="openai",
        harvester_embedding_base_url="http://127.0.0.1:11435",
        harvester_embedding_model="nomic-embed-text",
        artifact_tenant_id="evaluator",
        brief_tenant_id=None,
        codex_model="gpt-5.6-luna",
        codex_timeout_seconds=600.0,
        baseline_python_executable="C:/Python313/python.exe",
    )

    config = build_config(args)

    assert config.task.task_id == REQUIREMENT_COVERAGE_TASK_ID
    assert config.codex_config.model == "gpt-5.6-luna"
    assert config.codex_config.timeout_seconds == 600.0
    assert config.runtime_config.ollama_base_url == "http://127.0.0.1:11435"
    assert config.environment["CHIPS_E5_BASE_URL"] == "http://127.0.0.1:38002"
