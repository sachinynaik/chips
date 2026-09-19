from __future__ import annotations

from pathlib import Path

from chips.evaluation.forward_file_signals_cli import build_config, parse_args


def test_cli_builds_a_fully_explicit_repository_scoped_evaluator_config(tmp_path: Path) -> None:
    args = parse_args(
        [
            "--repository", str(tmp_path / "repository"),
            "--repository-id", "21c77b12-5231-4153-a4cd-9b80ce8a7059",
            "--base-revision", "a" * 40,
            "--database-url", "postgresql://postgres@127.0.0.1/chips_replay_forward_file_signals_not_provided_v1",
            "--baseline-worktree-root", str(tmp_path / "baselines"),
            "--arm-worktree-root", str(tmp_path / "arms"),
            "--evaluator-root", str(tmp_path / "evaluator"),
            "--evaluation-id", "file-signals-eval-1",
            "--dependency-lock-identity", "lock:abc",
            "--environment-identity", "e5:local",
            "--embedding-base-url", "http://localhost:38002",
            "--embedding-model", "intfloat/multilingual-e5-base",
            "--embedding-version", "1.0.0",
            "--embedding-dimensions", "768",
            "--embedding-api-style", "chips",
        ]
    )

    config = build_config(args)

    assert config.task.base_revision == "a" * 40
    assert str(config.runtime_config.repository_id) == "21c77b12-5231-4153-a4cd-9b80ce8a7059"
    assert config.artifact_tenant_id == "evaluator"
    assert config.brief_tenant_id is None
    assert config.environment == {
        "CHIPS_EMBEDDING_PROVIDER": "e5",
        "CHIPS_E5_BASE_URL": "http://localhost:38002",
        "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
        "CHIPS_E5_VERSION": "1.0.0",
        "CHIPS_E5_DIMENSIONS": "768",
        "CHIPS_E5_API_STYLE": "chips",
    }
    assert config.reproducibility.dependency_lock_identity == "lock:abc"
    assert config.reproducibility.environment_identity == "e5:local"
